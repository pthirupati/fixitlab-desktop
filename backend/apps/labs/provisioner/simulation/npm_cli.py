"""`node` and `npm` over the packages installed in this guest: what npm installs is on disk and stays there.

Running JavaScript is not modelled by this terminal; the package operations are.
"""
from __future__ import annotations

import json

from . import pkgsys
from .lw_core import CmdOut

# name -> (version, command it puts on PATH when installed globally)
REGISTRY = {
    "express": ("4.19.2", ""), "lodash": ("4.17.21", ""), "axios": ("1.7.2", ""), "react": ("18.3.1", ""),
    "react-dom": ("18.3.1", ""), "next": ("14.2.4", "next"), "typescript": ("5.4.5", "tsc"), "eslint": ("8.57.0", "eslint"),
    "prettier": ("3.3.2", "prettier"), "jest": ("29.7.0", "jest"), "nodemon": ("3.1.3", "nodemon"), "pm2": ("5.4.1", "pm2"),
    "yarn": ("1.22.22", "yarn"), "vite": ("5.3.1", "vite"), "webpack": ("5.92.1", ""), "dotenv": ("16.4.5", ""),
    "pg": ("8.12.0", ""), "redis": ("4.6.14", ""), "mongoose": ("8.4.4", ""), "cors": ("2.8.5", ""), "helmet": ("7.1.0", ""),
    "morgan": ("1.10.0", ""), "jsonwebtoken": ("9.0.2", ""), "bcrypt": ("5.1.1", ""), "winston": ("3.13.0", ""),
    "serve": ("14.2.3", "serve"), "http-server": ("14.1.1", "http-server"), "ts-node": ("10.9.2", "ts-node"),
    "mocha": ("10.5.1", "mocha"), "chai": ("5.1.1", ""), "socket.io": ("4.7.5", ""), "fastify": ("4.28.0", ""),
}
GLOBAL = "/usr/local/lib/node_modules"


def _fail(text: str, code: int = 1) -> CmdOut:
    return CmdOut(text, code)


def _version(state, root: str, name: str) -> str | None:
    try:
        return json.loads(state.read_file(f"{root}/{name}/package.json") or "")["version"]
    except (ValueError, KeyError, TypeError):
        return None


def _listing(state, root: str) -> list[tuple[str, str]]:
    names = state.list_dir(root) or []
    return [(n, v) for n in sorted(names) if (v := _version(state, root, n))]


def _spec(word: str) -> tuple[str, str]:
    name, at, wanted = word.rpartition("@")
    return (name, wanted) if at and name else (word, "")


def _read_manifest(state, path: str) -> dict | None:
    text = state.read_file(path)
    if text is None:
        return None
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


def _write(state, path: str, data: dict) -> None:
    parent = path.rsplit("/", 1)[0]
    parts = parent.split("/")[1:]
    for depth in range(1, len(parts) + 1):
        here = "/" + "/".join(parts[:depth])
        if here not in state.vfs:
            state._mkdir(here)  # noqa: SLF001
    state.write_file(path, json.dumps(data, indent=2) + "\n")


def run(shell, parts: list[str]) -> CmdOut:
    state = shell.state
    cmd, args = parts[0], parts[1:]
    if cmd == "node":
        return _fail("node: running JavaScript is not modelled by this lab terminal; `node --version` and npm package "
                     "operations are")
    if cmd == "npx":
        return _fail("npx: running packages is not modelled by this lab terminal")
    flags = {a for a in args if a.startswith("-")}
    words = [a for a in args if not a.startswith("-")]
    sub, names = (words[0], words[1:]) if words else ("", [])
    everywhere = bool(flags & {"-g", "--global"})
    cwd = state.cwd.rstrip("/")
    root = GLOBAL if everywhere else f"{cwd}/node_modules"
    manifest_path = f"{cwd}/package.json"
    try:
        manifest = _read_manifest(state, manifest_path)
    except ValueError:
        return _fail(f"npm ERR! code EJSONPARSE\nnpm ERR! Failed to parse JSON data in {manifest_path}")
    if sub == "init":
        if not flags & {"-y", "--yes"}:
            return _fail("npm init: the questions are not modelled by this lab terminal; use npm init -y")
        data = manifest or {"name": cwd.rsplit("/", 1)[-1] or "app", "version": "1.0.0", "description": "", "main": "index.js",
                            "scripts": {"test": "echo \"Error: no test specified\" && exit 1"}, "license": "ISC"}
        _write(state, manifest_path, data)
        return CmdOut(f"Wrote to {manifest_path}:\n\n{json.dumps(data, indent=2)}", 0)
    if sub in ("install", "i", "add", "ci"):
        if everywhere and state.current_user != "root":
            return _fail(f"npm ERR! code EACCES\nnpm ERR! Error: EACCES: permission denied, mkdir '{GLOBAL}'", 243)
        wanted = [_spec(n) for n in names]
        if not wanted:
            if manifest is None:
                return _fail(f"npm ERR! code ENOENT\nnpm ERR! path {manifest_path}\nnpm ERR! Could not read package.json", 254)
            wanted = [(n, v.lstrip("^~")) for key in ("dependencies", "devDependencies") for n, v in manifest.get(key, {}).items()]
        for name, _v in wanted:
            if name not in REGISTRY:
                return _fail(f"npm ERR! code E404\nnpm ERR! 404 Not Found - GET https://registry.npmjs.org/{name} - Not found")
        added = 0
        for name, asked in wanted:
            ver, command = REGISTRY[name]
            ver = asked if asked and asked[0].isdigit() else ver
            added += _version(state, root, name) != ver
            _write(state, f"{root}/{name}/package.json", {"name": name, "version": ver})
            if everywhere and command:
                state.write_file(f"/usr/local/bin/{command}", pkgsys.ELF)
                state.vfs[f"/usr/local/bin/{command}"]["mode"] = "755"
                state.installed_binaries[command] = f"/usr/local/bin/{command}"
            elif not everywhere and names:
                data = manifest or {"name": cwd.rsplit("/", 1)[-1] or "app", "version": "1.0.0"}
                key = "devDependencies" if flags & {"-D", "--save-dev"} else "dependencies"
                data.setdefault(key, {})[name] = f"^{ver}"
                manifest = data
                _write(state, manifest_path, data)
        return CmdOut(f"\nadded {added} package{'s' if added != 1 else ''} in 1s" if added else "\nup to date in 300ms", 0)
    if sub in ("uninstall", "remove", "rm", "un"):
        if everywhere and state.current_user != "root":
            return _fail(f"npm ERR! code EACCES\nnpm ERR! Error: EACCES: permission denied, rmdir '{GLOBAL}'", 243)
        removed = 0
        for name in names:
            if _version(state, root, name) is not None:
                removed += 1
                for path in [p for p in state.vfs if p == f"{root}/{name}" or p.startswith(f"{root}/{name}/")]:
                    del state.vfs[path]
                command = REGISTRY.get(name, ("", ""))[1]
                if everywhere and command:
                    state.vfs.pop(f"/usr/local/bin/{command}", None)
                    state.installed_binaries.pop(command, None)
            if manifest and not everywhere:
                for key in ("dependencies", "devDependencies"):
                    manifest.get(key, {}).pop(name, None)
        if manifest and not everywhere:
            _write(state, manifest_path, manifest)
        return CmdOut(f"\nremoved {removed} package{'s' if removed != 1 else ''} in 400ms" if removed else "\nup to date in 300ms", 0)
    if sub in ("list", "ls", "ll"):
        rows = _listing(state, root)
        if everywhere and "npm" in state.installed_binaries:
            name = pkgsys.canon(state, "npm")
            if name:
                rows = sorted([*rows, ("npm", pkgsys.version(state, name))])
        label = "/usr/local/lib" if everywhere else f"{(manifest or {}).get('name', cwd.rsplit('/', 1)[-1])}@" \
            f"{(manifest or {}).get('version', '1.0.0')} {cwd}"
        if names:
            rows = [r for r in rows if r[0] in names]
        tree = [f"{'└──' if i == len(rows) - 1 else '├──'} {n}@{v}" for i, (n, v) in enumerate(rows)] or ["└── (empty)"]
        return CmdOut("\n".join([label, *tree]), 1 if names and not rows else 0)
    if sub == "view" and names:
        row = REGISTRY.get(names[0])
        return CmdOut(row[0], 0) if row else _fail(f"npm ERR! code E404\nnpm ERR! 404 '{names[0]}' is not in this registry.")
    return _fail(f"npm: `{sub or 'help'}` is not modelled by this lab terminal (init -y, install, uninstall, list, view are)")
