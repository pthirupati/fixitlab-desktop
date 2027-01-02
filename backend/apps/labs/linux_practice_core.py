"""Building blocks for the composed Linux / RHEL graded labs: a `Fault` is one seeded problem with its state checks,
reference commands, hint text and collateral guard; a lab is several non-interfering faults on one host.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from apps.labs.provisioner.simulation import linux_labs as L
from apps.labs.provisioner.simulation import lw_fs, lw_net, lw_pkg, lw_sec, lw_sys
from apps.labs.provisioner.simulation.lw_core import exists, lx, mode_of, node, owner_of

GIB = L.GIB if hasattr(L, "GIB") else 1024 ** 3


@dataclass
class Fault:
    key: str
    name: str                      # short phrase used in titles
    setup: Callable                # state -> None
    tasks: list                    # [(text, check)] where check(state) -> (bool, detail)
    fix: list                      # reference shell commands
    symptom: str
    objective: str
    look: str                      # hint: where to look
    concept: str                   # hint: what matters
    shape: str                     # hint: command shape
    res: tuple = ()                # exclusive resources; faults sharing one are never combined
    keep: str = ""                 # what must not be damaged
    guard: Optional[Callable] = None
    damage: list = field(default_factory=list)
    tags: list = field(default_factory=list)
    limit: str = ""


FAULTS: dict = {}


def fault(*res):
    """Register a fault factory `f(n) -> Fault`; `res` are the resources it owns."""
    def deco(fn):
        key = fn.__name__

        def make(n: int) -> Fault:
            f = fn(n)
            f.key = key
            f.res = tuple(res) or (key,)
            return f
        FAULTS[key] = (make, tuple(res) or (key,))
        return fn
    return deco


def F(**kw) -> Fault:
    kw.setdefault("key", "")
    return Fault(**kw)


def pick(seq, n: int):
    return seq[n % len(seq)]


# --------------------------------------------------------------------------- state readers
def svc(state, name):
    return state.services.get(name)


def is_active(state, name) -> bool:
    s = svc(state, name)
    return bool(s and s.active == "active")


def is_enabled(state, name) -> bool:
    s = svc(state, name)
    return bool(s and s.enabled == "enabled")


def read(state, path) -> str:
    return state.read_file(path) or ""


def mode(state, path) -> int:
    return int(mode_of(state, path) or "0", 8) if exists(state, path) else 0


def owner(state, path) -> tuple:
    return owner_of(state, path) if exists(state, path) else ("", "")


def conf_value(state, path, key, sep=r"(?:\s*=\s*|\s+)") -> Optional[str]:
    """Last uncommented `key value` / `key=value` line wins."""
    val = None
    for line in read(state, path).splitlines():
        line = line.strip()
        if line.startswith(("#", ";")):
            continue
        m = re.match(rf"{re.escape(key)}{sep}(.*)$", line)
        if m:
            val = m.group(1).strip()
    return val


def dropin_value(state, main, dropdir, key) -> Optional[str]:
    """systemd-style: main file first, then drop-ins in name order."""
    val = conf_value(state, main, key)
    for p in sorted(x for x in state.vfs if x.startswith(dropdir + "/") and x.endswith(".conf")):
        v = conf_value(state, p, key)
        val = v if v is not None else val
    return val


def unit_props(state, unit, loaded=True) -> dict:
    return lw_sys.props_of(state, unit, use_loaded=loaded)


def in_group(state, user, group) -> bool:
    u = state.users.get(user)
    g = state.groups.get(group)
    return bool(u and g and (u.gid == g[0] or u.uid in g[1:]))


def yes(cond, detail=""):
    return (bool(cond), "" if cond else detail)


# --------------------------------------------------------------------------- world helpers
def put(state, path, content="", mode_="644", own="root", grp=None, **kw):
    parent = path.rsplit("/", 1)[0]
    if parent and parent not in state.vfs:
        L.mkdir(state, parent)
    L.mkfile(state, path, content, mode_, own, grp, **kw)


def unit(state, name, exe="/usr/bin/sleep infinity", *, desc="", user="", extra="", unit_extra="", active=True, enabled=True):
    text = (f"[Unit]\nDescription={desc or name + ' service'}\n{unit_extra}\n[Service]\nType=simple\n"
            + (f"User={user}\n" if user else "") + f"ExecStart={exe}\n{extra}\n[Install]\nWantedBy=multi-user.target\n")
    L.add_unit(state, name, text, enabled="enabled" if enabled else "disabled")
    if active:
        L.start_unit(state, name)


def appbin(state, path, body="exec sleep infinity"):
    put(state, path, f"#!/bin/bash\n{body}\n", "755")


def remember_sha(state, *paths):
    for p in paths:
        L.remember(state, "sha:" + p, L.sha(state, p))


def same(state, path) -> bool:
    return L.sha(state, path) == L.recall(state, "sha:" + path)


def write_cmd(path, text) -> str:
    """A `printf` command that writes `text` to `path` (no heredoc, one line)."""
    body = text.replace("\\", "\\\\").replace("%", "%%").replace("\n", "\\n").replace("'", "'\\''")
    return f"printf '{body}' > {path}"


# --------------------------------------------------------------------------- assembly
def assemble(slug: str, tech: str, difficulty: str, title: str, specs: list, *, lead: str = "") -> L.Lab:
    """specs = [(fault_key, n)]."""
    # order matters for the reference solution: save a hand-opened firewall rule before any reload, and
    # repair a repository that stops every dnf command before anything that needs dnf
    faults = [FAULTS[k][0](n) for k, n in sorted(specs, key=lambda x: 0 if x[0] == "f_runtime" or x[0].startswith("sm_") else 1 if x[0] == "k_url" else 2)]
    tasks, objectives = [], []
    owners = []
    for f in faults:
        for text, check in f.tasks:
            tasks.append(L.Task(f"t{len(tasks) + 1}", text, check))
            owners.append(f.key)
        objectives.append(f.objective)
    while len(objectives) < 3:
        objectives.append("Verify the result on the live host before closing the ticket")
    host = f"{'rhel' if tech == 'rhel-linux' else 'srv'}-{sum(map(ord, slug)) % 90 + 10}"

    def setup(state):
        # the subscription world replaces the mirror list, so it has to be built before any team repository
        for f in sorted(faults, key=lambda x: not x.key.startswith("sm_")):
            f.setup(state)
        L.remember(state, "selinux", state.selinux_mode)
        L.remember(state, "core", [s for s in ("sshd", "firewalld", "crond", "NetworkManager", "rsyslog") if is_active(state, s)])

    def constraint(state):
        for f in faults:
            if f.guard:
                ok_, why = f.guard(state)
                if not ok_:
                    return False, why
        if L.recall(state, "selinux") == "Enforcing" and state.selinux_mode != "Enforcing":
            return False, "SELinux was taken out of enforcing mode"
        if "se_mode" not in [f.key for f in faults] and state.selinux_mode == "Disabled":
            return False, "SELinux was disabled"
        for s in L.recall(state, "core") or []:
            if not is_active(state, s):
                return False, f"{s}.service is no longer running"
        return True, ""

    n = len(faults)
    keeps = [f.keep for f in faults if f.keep]
    constraint_text = ("; ".join(keeps) + "; " if keeps else "") + "SELinux and core services stay on"
    fix = [c for f in faults for c in f.fix]
    num = lambda i: f"({i + 1}) "  # noqa: E731
    looks = " ".join(num(i) + f.look for i, f in enumerate(faults))
    concepts = " ".join(num(i) + f.concept for i, f in enumerate(faults))
    shapes = " ".join(num(i) + f.shape for i, f in enumerate(faults))
    half = (n + 1) // 2
    first = "; ".join(c for f in faults[:half] for c in f.fix)
    hints = [(0, f"There are {n} separate problems; check each one before changing anything. {looks}"),
             (10, concepts), (25, f"Commands to work with: {shapes}"),
             (40, f"Exact commands for the first part: {first}"),
             (60, "Full sequence: " + "; ".join(fix))]
    summary = " ".join(f"{f.objective}." for f in faults)
    ticket = (lead + " " if lead else "") + f"{host} was handed over with open items: " + " ".join(num(i) + f.symptom for i, f in enumerate(faults))
    damage = [[d] for f in faults for d in f.damage[:1]] or [["setenforce 0"]]
    limits = sorted({f.limit for f in faults if f.limit}) or ["The host is a training host: only the services and commands the ticket needs behave fully."]
    partial = [[c for c in f.fix] for f in faults]
    lab = L.Lab(slug=slug, tech=tech, title=title, difficulty=difficulty, minutes={"easy": 15, "medium": 25, "hard": 35}[difficulty],
                xp={"easy": 150, "medium": 250, "hard": 350}[difficulty], priority="Medium", summary=summary, ticket=ticket,
                symptom=" ".join(f.symptom for f in faults), objectives=objectives, hints=hints,
                solution=" ".join(num(i) + f.concept for i, f in enumerate(faults)) + " Commands: " + "; ".join(fix),
                tags=sorted({t for f in faults for t in f.tags}) or ["linux"], learn=[f.objective for f in faults], setup=setup,
                tasks=tasks, constraint_text=constraint_text, constraint=constraint, fix=fix, limits=limits, partial=partial,
                hostname=host, damage=damage)
    lab.fault_keys = [f.key for f in faults]
    lab.task_looks = [f.look for f in faults for _ in f.tasks]  # the observation behind each guided step
    return lab


__all__ = [n for n in dir() if not n.startswith("__")]
