"""Shared parts of the smaller technology tracks: a per-lab world kept in the host state, command handlers that only answer
in a lab that has that world, and a short way to declare a graded lab."""
from __future__ import annotations

import copy

from apps.labs.provisioner.simulation import linux_world
from apps.labs.provisioner.simulation.linux_labs import mkdir, mkfile
from apps.labs.provisioner.simulation.lw_core import fail, lx, ok

from .common import lab

__all__ = ["command", "fail", "install", "lines", "mk", "ok", "opt", "put", "read", "world"]


def world(state, key: str):
    return lx(state).get("track", {}).get(key)


def install(state, key: str, data: dict, files: dict | None = None, bins: tuple = ()) -> None:
    lx(state).setdefault("track", {})[key] = copy.deepcopy(data)  # each session changes its own
    for path, text in (files or {}).items():
        put(state, path, text)
    for name in bins:
        put(state, f"/usr/bin/{name}", "#!/bin/sh\n", "755")


def put(state, path: str, text: str, mode: str = "644") -> None:
    mkdir(state, path.rsplit("/", 1)[0] or "/")
    mkfile(state, path, text, mode)


def read(state, path: str) -> str:
    return state.read_file(path) or ""


def lines(state, path: str) -> list:
    """The settings of a file: its lines without blanks and comments."""
    return [x.strip() for x in read(state, path).splitlines() if x.strip() and not x.strip().startswith("#")]


def opt(args: list, flag: str, default: str = "") -> str:
    """The value of `--flag value` or `--flag=value`."""
    for i, a in enumerate(args):
        if a == flag and i + 1 < len(args):
            return args[i + 1]
        if a.startswith(flag + "="):
            return a[len(flag) + 1:]
    return default


def command(name: str, key: str):
    """Answer `name` in labs that have the `key` world; anywhere else the command behaves as before."""
    def wrap(fn):
        old = linux_world.HANDLERS.get(name)

        def handler(shell, args):
            data = world(shell.state, key)
            if data is None:
                return old(shell, args) if old else None
            return fn(shell.state, data, args)

        linux_world.HANDLERS[name] = handler
        return fn

    return wrap


GROUPS = {"messaging": "platform-ops", "ci": "platform-ops", "cluster-addons": "k8s-platform", "openshift": "k8s-platform", "cilium": "k8s-platform", "web-tls": "web-identity", "identity": "web-identity", "detection": "sec-engineering", "policy": "sec-engineering", "hpc": "hpc-storage", "storage-open": "hpc-storage", "documents": "platform-ops", "helm": "k8s-platform"}  # a lab family -> the technology it is listed under


def mk(tech: str, slug: str, difficulty: str, title: str, *, ticket: str, symptom: str, hints: list, setup, tasks: list,
       keep: tuple, fix: list, partial: list, damage: list, limits: list, learn: list):
    tech = GROUPS[tech]
    lab(slug, tech, difficulty, title, summary=symptom, ticket=ticket, symptom=symptom, objectives=[t for t, _ in tasks],
        hints=hints, solution=hints[-1], tags=[tech, *slug.split("-")[1:3]], learn=learn, setup=setup, tasks=tasks,
        constraint=keep, fix=fix, limits=limits, partial=partial, damage=damage)
