"""A small Ansible Galaxy fixture and the inventory-file parser used by sourced inventories and `ansible-playbook -i`.

Galaxy: a few roles and collections with versions, so `roles/requirements.yml` and `collections/requirements.yml` in a project can
genuinely resolve or fail. Project syncs install what the requirements ask for (as AWX does) and name what could not be found.

Inventory files: INI (`[group]`, `[group:children]`, `[group:vars]`, `web[01:03]`) and YAML (`all: children: ...`).
"""

from __future__ import annotations

import re
from typing import Any

import yaml

CHRONY_TASKS = """---
- name: Install chrony
  ansible.builtin.package:
    name: chrony
    state: present

- name: Render chrony.conf
  ansible.builtin.template:
    src: chrony.conf.j2
    dest: /etc/chrony.conf
    mode: "0644"
  notify: Restart chronyd

- name: Enable and start chronyd
  ansible.builtin.service:
    name: chronyd
    state: started
    enabled: true
"""
CHRONY_HANDLERS = "---\n- name: Restart chronyd\n  ansible.builtin.service:\n    name: chronyd\n    state: restarted\n"

ROLES: dict[str, dict[str, dict[str, str]]] = {
    "fixitlab.chrony": {
        "1.0.0": {"tasks/main.yml": CHRONY_TASKS, "handlers/main.yml": CHRONY_HANDLERS,
                  "defaults/main.yml": "---\nchrony_pool: 2.rocky.pool.ntp.org\n",
                  "templates/chrony.conf.j2": "# managed by fixitlab.chrony 1.0.0\npool {{ chrony_pool }} iburst\n"},
        "1.2.0": {"tasks/main.yml": CHRONY_TASKS, "handlers/main.yml": CHRONY_HANDLERS,
                  "defaults/main.yml": "---\nchrony_pool: 2.rocky.pool.ntp.org\nchrony_makestep: \"1.0 3\"\n",
                  "templates/chrony.conf.j2": "# managed by fixitlab.chrony 1.2.0\npool {{ chrony_pool }} iburst\nmakestep {{ chrony_makestep }}\n"},
    },
    "fixitlab.motd": {
        "1.0.0": {"tasks/main.yml": "---\n- name: Set the message of the day\n  ansible.builtin.copy:\n    content: \"{{ motd_text }}\\n\"\n    dest: /etc/motd\n    mode: \"0644\"\n",
                  "defaults/main.yml": "---\nmotd_text: Authorized use only\n"},
    },
}
COLLECTIONS: dict[str, list[str]] = {
    "community.general": ["7.5.0", "8.6.0"],
    "ansible.posix": ["1.5.4"],
    "fixitlab.platform": ["1.0.0"],
}


def _entries(text: str) -> tuple[list[Any], list[Any], str]:
    """(role entries, collection entries, error) from a requirements.yml (legacy list or the new `roles:` / `collections:` mapping)."""
    try:
        data = yaml.safe_load(text or "")
    except yaml.YAMLError as exc:
        return [], [], f"ERROR! Unable to parse the requirements file: {getattr(exc, 'problem', exc)}"
    if data is None:
        return [], [], ""
    if isinstance(data, list):
        return data, [], ""
    if isinstance(data, dict):
        return list(data.get("roles") or []), list(data.get("collections") or []), ""
    return [], [], "ERROR! Expecting requirements file to be a list or a mapping with `roles` and/or `collections`"


def _spec(entry: Any) -> tuple[str, str]:
    if isinstance(entry, str):
        name, _, ver = entry.partition(",")
        return name.strip(), ver.strip()
    if isinstance(entry, dict):
        name = str(entry.get("name") or entry.get("src") or "")
        return name, str(entry.get("version") or "")
    return "", ""


def _ver_ok(version: str, available: list[str]) -> str | None:
    if not version or version in ("*", "latest"):
        return sorted(available, key=lambda v: [int(p) for p in v.split(".") if p.isdigit()])[-1]
    return version if version in available else None


def install_requirements(files: dict[str, str]) -> dict:
    """Resolve roles/requirements.yml and collections/requirements.yml. Returns {files: {path: text}, roles: [..], collections: [..], errors: [..]}."""
    out_files: dict[str, str] = {}
    roles: list[str] = []
    collections: list[str] = []
    errors: list[str] = []
    role_entries: list[Any] = []
    coll_entries: list[Any] = []
    for path in ("roles/requirements.yml", "requirements.yml", "collections/requirements.yml"):
        if path not in files:
            continue
        r, c, err = _entries(files[path])
        if err:
            errors.append(f"{path}: {err}")
            continue
        role_entries += r
        coll_entries += c
    for entry in role_entries:
        name, ver = _spec(entry)
        if not name:
            errors.append("ERROR! Role requirement is missing a name or src")
            continue
        if name.startswith(("git+", "http", "git@")):
            errors.append(f"[WARNING]: - {name} was NOT installed successfully: Failed to fetch the repository (no network from the execution environment).")
            continue
        cat = ROLES.get(name)
        if cat is None:
            errors.append(f"[WARNING]: - {name} was NOT installed successfully: - the role {name} was not found on https://galaxy.ansible.com/api/")
            continue
        v = _ver_ok(ver, list(cat))
        if v is None:
            errors.append(f"[WARNING]: - {name} was NOT installed successfully: - the role {name} (version {ver}) was not found; available: {', '.join(cat)}")
            continue
        for rel, text in cat[v].items():
            out_files[f"roles/{name}/{rel}"] = text
        roles.append(f"{name},{v}")
    for entry in coll_entries:
        name, ver = _spec(entry)
        if not name:
            errors.append("ERROR! Collection requirement is missing a name")
            continue
        cat = COLLECTIONS.get(name)
        if cat is None:
            errors.append(f"ERROR! Failed to resolve the requested dependencies map. Could not satisfy the following requirements:\n* {name}:{ver or '*'} (direct request)")
            continue
        v = _ver_ok(ver.lstrip("=>~^ ") if ver else "", cat)
        if v is None:
            errors.append(f"ERROR! Failed to resolve the requested dependencies map. Could not satisfy the following requirements:\n* {name}:{ver} (direct request)\n  available versions: {', '.join(cat)}")
            continue
        collections.append(name)
    return {"files": out_files, "roles": roles, "collections": collections, "errors": errors}


# ───────────────────────────── inventory files ─────────────────────────────

def _expand(name: str) -> list[str]:
    m = re.search(r"\[(\w+):(\w+)\]", name)
    if not m:
        return [name]
    a, b = m.group(1), m.group(2)
    if a.isdigit() and b.isdigit():
        width = len(a) if a.startswith("0") else 0
        items = [str(i).zfill(width) for i in range(int(a), int(b) + 1)]
    elif len(a) == 1 and len(b) == 1:
        items = [chr(c) for c in range(ord(a), ord(b) + 1)]
    else:
        return [name]
    if len(items) > 200:
        return [name]
    return [r for i in items for r in _expand(name[:m.start()] + i + name[m.end():])]


def _val(text: str) -> Any:
    t = text.strip()
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "'\"":
        return t[1:-1]
    try:
        return yaml.safe_load(t)
    except yaml.YAMLError:
        return t


def parse_inventory_file(text: str) -> dict:
    """{"hosts": {name: {"vars", "groups"}}, "groups": {g: {"vars", "children"}}, "errors": [..]} from an INI or YAML inventory file."""
    errors: list[str] = []
    hosts: dict[str, dict] = {}
    groups: dict[str, dict] = {}

    def grp(g: str) -> dict:
        return groups.setdefault(g, {"vars": {}, "children": []})

    def host(h: str) -> dict:
        return hosts.setdefault(h, {"vars": {}, "groups": [], "enabled": True})

    stripped = (text or "").lstrip()
    if stripped.startswith(("---", "all:")) or re.match(r"^[A-Za-z_][\w-]*:\s*$", stripped.splitlines()[0] if stripped else ""):
        try:
            data = yaml.safe_load(text) or {}
        except yaml.YAMLError as exc:
            return {"hosts": {}, "groups": {}, "errors": [f"Invalid YAML inventory: {getattr(exc, 'problem', exc)}"]}

        def walk(name: str, body: Any) -> None:
            body = body or {}
            g = grp(name) if name != "all" else grp("all")
            g["vars"].update(body.get("vars") or {})
            for h, hv in (body.get("hosts") or {}).items():
                he = host(str(h))
                he["vars"].update(hv or {})
                if name != "all" and name not in he["groups"]:
                    he["groups"].append(name)
            for child, cb in (body.get("children") or {}).items():
                if child not in g["children"] and name != "all":
                    g["children"].append(str(child))
                walk(str(child), cb)
        for top, body in data.items():
            walk(str(top), body)
        groups.pop("all", None)
        return {"hosts": hosts, "groups": groups, "errors": errors}

    section, kind = "ungrouped", "hosts"
    for n, raw in enumerate((text or "").splitlines(), 1):
        line = raw.split(" #")[0].strip() if not raw.strip().startswith(("#", ";")) else ""
        if not line:
            continue
        m = re.match(r"^\[([^\]]+)\]$", line)
        if m:
            sec = m.group(1)
            if ":" in sec:
                section, _, kind = sec.partition(":")
                if kind not in ("children", "vars"):
                    errors.append(f"line {n}: unknown section type '{kind}'")
                    kind = "hosts"
            else:
                section, kind = sec, "hosts"
            if section != "ungrouped":
                grp(section)
            continue
        if kind == "vars":
            if "=" not in line:
                errors.append(f"line {n}: expected key=value in [{section}:vars]")
                continue
            k, _, v = line.partition("=")
            grp(section)["vars"][k.strip()] = _val(v)
        elif kind == "children":
            grp(section)
            grp(line)
            if line not in groups[section]["children"]:
                groups[section]["children"].append(line)
        else:
            try:
                import shlex
                parts = shlex.split(line)
            except ValueError:
                errors.append(f"line {n}: unbalanced quote")
                continue
            for hn in _expand(parts[0]):
                he = host(hn)
                if section != "ungrouped" and section not in he["groups"]:
                    he["groups"].append(section)
                for kv in parts[1:]:
                    if "=" not in kv:
                        errors.append(f"line {n}: expected key=value, got '{kv}'")
                        continue
                    k, _, v = kv.partition("=")
                    he["vars"][k] = _val(v)
    return {"hosts": hosts, "groups": groups, "errors": errors}
