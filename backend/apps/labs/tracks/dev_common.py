"""Small helpers shared by the topic lab modules: read a YAML or JSON file of the lab, and record what a tool was asked."""
from __future__ import annotations

import json

import yaml

from .devkit import read, write_cmd
from .kit import world

W = "/root/work"


def load(state, name: str):
    """The parsed file (YAML covers JSON), or {} when it is missing or not valid."""
    try:
        doc = yaml.safe_load(read(state, name if name.startswith("/") else f"{W}/{name}"))
    except yaml.YAMLError:
        return {}
    return doc if doc is not None else {}


def text(state, name: str) -> str:
    return read(state, name if name.startswith("/") else f"{W}/{name}")


def code(state, name: str) -> str:
    """The file without comment lines, so a commented-out setting does not count."""
    return "\n".join(x for x in text(state, name).splitlines() if not x.strip().startswith("#"))


def runs(state) -> list:
    return world(state, "dev").setdefault("runs", [])


def dumps(obj) -> str:
    return json.dumps(obj, indent=1) + "\n"


def wr(name: str, body: str) -> str:
    return write_cmd(name if name.startswith("/") else f"{W}/{name}", body)


def check(cond, why: str):
    return (bool(cond), "" if cond else why)
