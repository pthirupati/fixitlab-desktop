"""Combined-ticket labs: one lab seeds two independent faults of the same engine and grades both.

Each entry of ``practice_composites.json`` names two registered graded labs ("parts"). The composite applies both seeds,
keeps every task of both and keeps both parts' own constraints, so nothing is graded that the parts do not already check.
The pairs are generated and screened by ``scripts/practice_infra_authoring.py``.
"""
from __future__ import annotations

import json
from collections import ChainMap
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from .infra_fault_kit import part

DATA = Path(__file__).with_name("practice_composites.json")


@lru_cache(maxsize=1)
def table() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8")) if DATA.exists() else {}


def _mine(kind: str):
    return [(slug, e) for slug, e in table().items() if e["engine"] == kind]


def _both(*fns):
    def setup(state):
        for fn in fns:
            fn(state)
    return setup


@contextmanager
def _keep_world():
    """GPU seeds start by rebuilding the node; the second seed must add to the node the first one prepared."""
    from . import gpu_labs_node, gpu_labs_serving
    saved = [(m, m.rebuild) for m in (gpu_labs_node, gpu_labs_serving) if hasattr(m, "rebuild")]
    try:
        for m, _fn in saved:
            m.rebuild = lambda *args, **kwargs: None
        yield
    finally:
        for m, fn in saved:
            m.rebuild = fn


def _both_gpu(first, *rest):
    def setup(state):
        first(state)
        with _keep_world():
            for fn in rest:
                fn(state)
    return setup


def _tid(n: int, tid: str) -> str:
    return f"p{n}_{tid}"


def register_netapp(labs: dict, tasks: dict, outcomes: dict, slug: str, parts: list[str]) -> None:
    a, b = (labs[p] for p in parts)

    def validate(state, fa=a[1], fb=b[1]):
        ok, why = fa(state)
        return (ok, why) if not ok else fb(state)

    labs[slug] = (_both(a[0], b[0]), validate)
    tasks[slug] = [(_tid(n, t[0]), t[1], t[2]) for n, p in enumerate(parts, 1) for t in tasks[p]]
    outcomes[slug] = {_tid(n, k): v for n, p in enumerate(parts, 1) for k, v in outcomes[p].items()}


def register_dellemc(labs: dict, slug: str, parts: list[str]) -> None:
    a, b = (labs[p] for p in parts)
    labs[slug] = {**a, "setup": _both(a["setup"], b["setup"]),
                  "tasks": [(_tid(n, t[0]), *t[1:]) for n, p in enumerate(parts, 1) for t in labs[p]["tasks"]],
                  "constraints": [*a["constraints"], *b["constraints"]]}


def _register(register, slug: str, title: str, ticket: str, parts: list[dict], join=_both) -> None:
    register(slug, title=title, ticket=ticket, setup=join(*[p["setup"] for p in parts]),
             tasks=[(_tid(n, t[0]), *t[1:]) for n, p in enumerate(parts, 1) for t in p["tasks"]],
             constraints=[c for p in parts for c in p["constraints"]],
             limitations=list(dict.fromkeys(x for p in parts for x in p["limitations"])))


def netapp() -> None:
    from .infra_fault_kit import netapp_parts
    from .netapp_labs import LABS
    from .netapp_tasks import OUTCOMES, TASKS
    for slug, e in _mine("netapp"):
        register_netapp(*netapp_parts(LABS, TASKS, OUTCOMES, e["parts"]), slug, e["parts"])


def dellemc() -> None:
    from .dellemc_labs import LABS
    for slug, e in _mine("dellemc"):
        parts = [_part(p, LABS) for p in e["parts"]]
        register_dellemc(ChainMap(LABS, dict(zip(e["parts"], parts))), slug, e["parts"])
        LABS[slug].update(title=e["title"], ticket=e["ticket"],
                          limitations=list(dict.fromkeys(x for p in parts for x in p.get("limitations", []))))


def datacenter() -> None:
    from . import datacenter_labs as dl
    for slug, e in _mine("datacenter"):
        _register(dl.register, slug, e["title"], e["ticket"], [_part(p, dl.LABS) for p in e["parts"]])


def _part(key: str, labs: dict) -> dict:
    """A registered lab, or (``tf-`` keys) a topic fault that exists only as a part of combined-ticket labs."""
    return part(key) if key.startswith("tf-") else labs[key]


def commvault_part(slug: str, labset) -> dict:
    """A part from the ops LabSet, or from the older (setup, validate) tables plus their task list."""
    if slug.startswith("tf-"):
        return part(slug)
    if slug in labset.labs:
        return labset.labs[slug]
    from . import commvault_labs as cl
    from .commvault_tasks import TASKS
    setup, validate = cl.LABS[slug]
    return {"setup": setup, "tasks": TASKS[slug], "constraints": [validate], "limitations": []}


def gpu_part(slug: str, ls) -> dict:
    """``t:<key>`` is a topic fault (gpu_topics); anything else is a registered graded lab."""
    if slug.startswith("t:"):
        from . import gpu_topics
        return gpu_topics.part(slug[2:])
    return ls.labs[slug]


def labset(ls) -> None:
    """Hook called by ``graded_labs.LabSet`` once its families are loaded."""
    if ls.key == "baremetal":
        from .baremetal_labs_modules import register_modules
        for slug, e in _mine("bm_modules"):
            register_modules(ls.register, slug, e["title"], e["ticket"], e["parts"])
    for slug, e in _mine(ls.key):
        if ls.key == "commvault":
            parts = [commvault_part(p, ls) for p in e["parts"]]
        else:
            parts = [gpu_part(p, ls) for p in e["parts"]]
        _register(ls.register, slug, e["title"], e["ticket"], parts, _both_gpu if ls.key == "gpu" else _both)
