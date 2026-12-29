"""Cross-technology labs: one ticket whose fix spans two tools, graded on the state of both.

A lab is a list of *sides*. A console side ("vmware", "datacenter", "baremetal", "terraform", "k8s", "aws", "awx", "cicd", "monitoring") is an ordinary
registration under the same slug in that engine's registry (its hidden cross table), so opening that console seeds that
side of the fault and its own predicates grade it. The "linux" side is a world and a set of predicates on the lab's
terminal host. The lab passes only when every side passes; there is no marker file and no side can satisfy another.
"""
from __future__ import annotations

import copy
import importlib
from dataclasses import dataclass, field
from typing import Callable

SIDE_NAMES = {"vmware": "vSphere", "datacenter": "Datacenter", "baremetal": "MAAS / LXD", "terraform": "Terraform",
              "k8s": "Kubernetes", "aws": "AWS", "awx": "Ansible / AWX", "cicd": "CI/CD", "monitoring": "Monitoring",
              "linux": "Server terminal"}
# module, session-creating function, task-results function, validate function
_ENGINES = {
    "vmware": ("engine", "_ensure_session", "vmware_lab_task_results", "validate_vmware_lab"),
    "datacenter": ("datacenter_engine", "_ensure", "lab_task_results", "validate_datacenter_lab"),
    "baremetal": ("baremetal_engine", "_ensure", "lab_task_results", "validate_baremetal_lab"),
    "terraform": ("terraform_engine", "_ensure", "lab_task_results", "validate_terraform_lab"),
    "k8s": ("k8s_engine", "_ensure_session", "lab_task_results", "validate_k8s_lab"),
    "aws": ("aws_engine", "_ensure", "lab_task_results", "validate_aws_lab"),
    "awx": ("awx_engine", "_ensure", "lab_task_results", "validate_awx_lab"),
    "cicd": ("cicd_engine", "_ensure", "lab_task_results", "validate_cicd_lab"),
    "monitoring": ("monitoring_engine", "_ensure_session", "lab_task_results", "validate_monitoring_lab"),
}


@dataclass
class Host:
    """The Linux side: `setup(state)` plants the fault; each task is (id, text, hint, pred(state) -> (bool, why))."""
    hostname: str
    setup: Callable
    tasks: list
    constraint: Callable       # state -> (bool, why): no collateral damage on the host


@dataclass
class Cross:
    slug: str
    title: str
    ticket: str
    consoles: tuple            # console side kinds, in the order the learner meets them
    host: Host | None = None
    limitations: list = field(default_factory=list)


LABS: dict[str, Cross] = {}


class _SideLabs(dict):
    """An engine's own lab table that also answers `labs[slug]` for cross-technology sides.

    Some consoles (AWX, monitoring) read `LABS.labs[slug]` when they build their screen. Cross sides live in the hidden
    `cross` table, so only item lookup falls back to it: iteration, len and `in` still show the technology's own labs."""

    def __init__(self, own: dict, cross: dict):
        super().__init__(own)
        self.cross = cross

    def __missing__(self, key):
        return self.cross[key]


def _expose(kind: str) -> None:
    labset = getattr(importlib.import_module(f"apps.vmware_sim.{_ENGINES[kind][0]}"), "LABS", None)
    if labset is not None and hasattr(labset, "cross") and not isinstance(labset.labs, _SideLabs):
        labset.labs = _SideLabs(labset.labs, labset.cross)


def register(lab: Cross) -> None:
    for kind in lab.consoles:
        if kind in ("awx", "monitoring"):
            _expose(kind)
    if lab.slug in LABS:
        raise ValueError(f"duplicate cross-technology lab {lab.slug}")
    if len(lab.consoles) + (1 if lab.host else 0) < 2:
        raise ValueError(f"{lab.slug}: a cross-technology lab needs at least two sides")
    LABS[lab.slug] = lab


def has_lab(slug: str | None) -> bool:
    return (slug or "").lower() in LABS


def consoles_for(scenario) -> list[str]:
    """The consoles the lab page offers for a cross-technology lab (empty for every other lab).

    The lab-session payload carries the list serializer of the scenario, which has no `consoles`, so it is added from here.
    The scenario's own list wins; an unseeded row falls back to the sides registered for the lab."""
    lab = LABS.get((getattr(scenario, "slug", "") or "").lower())
    if lab is None:
        return []
    declared = [str(c).strip().lower() for c in (getattr(scenario, "consoles", None) or []) if str(c).strip()]
    return declared or [*lab.consoles, *(["terminal"] if lab.host else [])]


def apply_host(slug: str, shell) -> bool:
    """Plant the Linux side of `slug` on a freshly built terminal host. False when the lab has no Linux side."""
    lab = LABS.get((slug or "").lower())
    if lab is None or lab.host is None:
        return False
    from apps.labs.provisioner.simulation import linux_labs, linux_world, lw_boot
    state = shell.state
    linux_labs.begin(state, lab.slug, lab.host.hostname)
    lab.host.setup(state)
    state.scenario_slug = lab.slug
    state._scenario_preset_applied = True
    lw_boot.snapshot_persistent(state)
    linux_world.install(shell)
    return True


def _engine(kind: str):
    module, ensure, results, validate = _ENGINES[kind]
    mod = importlib.import_module(f"apps.vmware_sim.{module}")
    return getattr(mod, ensure), getattr(mod, results), getattr(mod, validate)


def _run(pred: Callable, state) -> tuple[bool, str]:
    try:
        ok, why = pred(state)
    except Exception as exc:  # noqa: BLE001 - a grader bug reads as "not done", never as a pass
        ok, why = False, f"could not evaluate this check ({type(exc).__name__})"
    return bool(ok), "" if ok else str(why)


def _host_rows(lab: Cross, state) -> list[dict]:
    rows = []
    for tid, text, hint, pred in lab.host.tasks:
        done, why = _run(pred, state) if state is not None else (False, "open the lab terminal first")
        rows.append({"id": f"linux:{tid}", "text": text, "do": hint, "done": done, "detail": why})
    return rows


def task_results(session_id: str, slug: str, host_state: Callable) -> list[dict] | None:
    lab = LABS.get((slug or "").lower())
    if lab is None:
        return None
    rows = []
    for kind in lab.consoles:
        ensure, results, _validate = _engine(kind)
        ensure(str(session_id), lab.slug)
        for row in results(str(session_id), lab.slug) or []:
            rows.append({**row, "id": f"{kind}:{row['id']}", "text": f"{SIDE_NAMES[kind]}: {row['text']}"})
    if lab.host:
        state = copy.deepcopy(host_state())
        rows += [{**r, "text": f"{SIDE_NAMES['linux']}: {r['text']}"} for r in _host_rows(lab, state)]
    return rows


def validate(session_id: str, slug: str, host_state: Callable) -> tuple[bool, str]:
    lab = LABS[(slug or "").lower()]
    for kind in lab.consoles:
        ensure, _results, check = _engine(kind)
        ensure(str(session_id), lab.slug)
        ok, why = check(str(session_id), lab.slug)
        if not ok:
            return False, f"{SIDE_NAMES[kind]}: {why}"
    if lab.host:
        state = copy.deepcopy(host_state())
        if state is None:
            return False, "Server terminal: the host is not running"
        for row in _host_rows(lab, state):
            if not row["done"]:
                return False, f"{SIDE_NAMES['linux']}: {row['detail'] or row['text']}"
        ok, why = _run(lab.host.constraint, state)
        if not ok:
            return False, f"Collateral damage on {lab.host.hostname}: {why}"
    return True, f"{lab.title}: every part of the ticket is resolved in both tools"


def validate_task(session_id: str, slug: str, task_id: str, host_state: Callable) -> tuple[bool, str]:
    for row in task_results(session_id, slug, host_state) or []:
        if row["id"] == task_id:
            return row["done"], row["detail"] or ("Task verified" if row["done"] else "Not done yet")
    return False, f"unknown task {task_id}"
