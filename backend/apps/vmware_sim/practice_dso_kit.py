"""Building blocks for the file-graded repair labs of devops, gitops, ansible, devsecops-supplychain, security and soc.

A module is one independent fault in one file: the broken file, the corrected file, `keep` (what must still be true afterwards, already
true on the broken file) and `need` (what the repair has to achieve). Both return None when satisfied, otherwise the reason.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Callable

import yaml


@dataclass(frozen=True)
class Mod:
    key: str
    name: str
    path: str
    bad: str
    good: str
    keep: Callable[[Any], "str | None"]
    need: Callable[[Any], "str | None"]
    task: str
    sym: str
    look: str
    concept: str
    change: str
    kw: tuple = ()


def parse(path: str, text: str) -> Any:
    low = path.lower()
    if low.endswith((".yml", ".yaml")):
        docs = [d for d in yaml.safe_load_all(text) if d is not None]
        return docs[0] if len(docs) == 1 else docs
    if low.endswith(".json"):
        return json.loads(text)
    return text


def problem(mod: Mod, files: dict, *, keep_only: bool = False) -> "str | None":
    if mod.path not in files:
        return f"{mod.path} has been removed"
    try:
        doc = parse(mod.path, files[mod.path])
    except Exception:  # noqa: BLE001
        return f"{mod.path} no longer parses"
    try:
        why = mod.keep(doc)
        if why or keep_only:
            return why
        return mod.need(doc)
    except Exception:  # noqa: BLE001 - a missing or retyped section means the file is not in a usable shape
        return f"{mod.path} is missing a section this lab needs, or a value has the wrong type"


def req(*pairs: tuple) -> "str | None":
    """First message whose condition is false. Conditions may be zero-argument callables so later ones can rely on earlier ones."""
    for cond, msg in pairs:
        if callable(cond):
            cond = cond()
        if not cond:
            return msg
    return None


def lines(text: str, comment: str = "#") -> list[str]:
    return [s for s in (ln.strip() for ln in str(text).splitlines()) if s and not s.startswith(comment)]


def words(text: str) -> list[list[str]]:
    return [ln.split() for ln in lines(text)]


def kv(text: str) -> dict:
    """`Key value` / `key=value` settings; keys lower-cased, the first occurrence wins (as sshd does)."""
    out: dict = {}
    for ln in lines(text):
        parts = re.split(r"\s*=\s*|\s+", ln, maxsplit=1)
        out.setdefault(parts[0].lower(), parts[1].strip() if len(parts) > 1 else "")
    return out


def ini(text: str) -> dict:
    out: dict = {"": {}}
    sec = ""
    for ln in lines(text):
        if ln.startswith(";"):
            continue
        if ln.startswith("[") and ln.endswith("]"):
            sec = ln[1:-1].strip()
            out.setdefault(sec, {})
        else:
            k, _, v = ln.partition("=")
            out[sec][k.strip()] = v.strip()
    return out


def as_list(v: Any) -> list:
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def truthy(v: Any) -> bool:
    return v is True or str(v).strip().lower() in ("yes", "true", "1", "on")


def falsy(v: Any) -> bool:
    return v is False or str(v).strip().lower() in ("no", "false", "0", "off")


def named(seq: list, name: str, key: str = "name") -> dict:
    return next((x for x in as_list(seq) if isinstance(x, dict) and x.get(key) == name), {})


def pinned_sha(ref: str) -> bool:
    return bool(re.search(r"@(sha256:)?[0-9a-f]{40}$|@sha256:[0-9a-f]{64}$", str(ref)))
