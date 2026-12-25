"""Shared registry for graded, state-derived labs on any simulation engine.

Same contract as `datacenter_labs.py` (the first user), packaged so each engine only supplies its own labs:

    from . import graded_labs
    LABS = graded_labs.LabSet("soc", families=("soc_labs_core",))     # module-level in `<tech>_labs.py`
    LABS.register("soc-xyz", title=..., ticket=..., setup=fn(state), tasks=[(id, text, hint, pred)], constraints=[pred],
                  limitations=[...])

A task predicate is `pred(state) -> (bool, why)` over the ENGINE state, never a marker flag the engine clears as a side
effect; the last task must depend on the earlier ones so nothing is vacuously true at the start. Constraints catch
collateral damage. Predicates fail closed (an exception is a failed check). Engines wire five things: setup in `_ensure`,
a `lab` block in `get_state`, refusal of one-click "fix/inject" shortcuts in graded labs (`GRADED_REFUSAL`), the grader
hook, and `lab_task_results` / `validate_<tech>_task` for the provisioner.
"""

from __future__ import annotations

import importlib
from typing import Callable

Pred = Callable[[dict], "tuple[bool, str]"]

GRADED_REFUSAL = ("This lab is graded on the real state of the environment. One-click fix and fault-injection training tools "
                  "are disabled here: repair the system itself.")


class LabSet:
    def __init__(self, key: str, families: tuple[str, ...] = ()) -> None:
        self.key, self.families, self.labs = key, families, {}
        self.cross: dict[str, dict] = {}
        self._loaded = False

    def register(self, slug: str, *, title: str, ticket: str, setup: Callable[[dict], None],
                 tasks: list[tuple[str, str, str, Pred]], constraints: list[Pred] | None = None,
                 limitations: list[str] | None = None) -> None:
        if slug in self.labs:
            raise ValueError(f"duplicate {self.key} lab {slug}")
        ids = [t[0] for t in tasks]
        if len(set(ids)) != len(ids) or len(tasks) < 2:
            raise ValueError(f"{slug}: needs at least two tasks with distinct ids")
        self.labs[slug] = {"title": title, "ticket": ticket, "setup": setup, "tasks": tasks,
                           "constraints": list(constraints or []), "limitations": list(limitations or [])}

    def register_cross(self, slug: str, **spec) -> None:
        """A side of a cross-technology lab (apps.labs.crosstech). Kept out of `labs` so this technology's own catalog and
        pinned lab lists are unchanged; every per-slug lookup below still finds it."""
        hidden, self.labs = self.labs, self.cross
        try:
            self.register(slug, **spec)
        finally:
            self.labs = hidden

    def get(self, slug: str | None) -> dict | None:
        key = (slug or "").lower()
        return self.labs.get(key) or self.cross.get(key)

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        for name in self.families:
            try:
                importlib.import_module(f"apps.vmware_sim.{name}")
            except ModuleNotFoundError as exc:
                if exc.name != f"apps.vmware_sim.{name}":
                    raise
        from . import practice_composites
        practice_composites.labset(self)

    def has_lab(self, slug: str | None) -> bool:
        self._load()
        return self.get(slug) is not None

    def setup_lab(self, state: dict, slug: str) -> None:
        self._load()
        lab = self.get(slug)
        lab["setup"](state)
        state["graded"], state["lab_slug"] = True, slug.lower()
        state["goal"] = {"title": lab["title"], "objective": lab["ticket"]}

    @staticmethod
    def _run(pred: Pred, state: dict) -> tuple[bool, str]:
        try:
            ok, why = pred(state)
        except Exception as exc:
            return False, f"could not evaluate this check ({exc.__class__.__name__})"
        return bool(ok), "" if ok else why

    def task_results(self, state: dict, slug: str) -> list[dict] | None:
        self._load()
        lab = self.get(slug)
        if lab is None:
            return None
        out = []
        for tid, text, hint, pred in lab["tasks"]:
            done, why = self._run(pred, state)
            out.append({"id": tid, "text": text, "do": hint, "done": done, "detail": why})
        return out

    def lab_block(self, state: dict, slug: str) -> dict | None:
        tasks = self.task_results(state, slug)
        if tasks is None:
            return None
        return {"tasks": tasks, "done": sum(1 for t in tasks if t["done"]), "total": len(tasks)}

    def validate(self, state: dict, slug: str) -> tuple[bool, str] | None:
        self._load()
        lab = self.get(slug)
        if lab is None:
            return None
        for res in self.task_results(state, slug) or []:
            if not res["done"]:
                return False, res["detail"] or f"not done yet: {res['text']}"
        for pred in lab["constraints"]:
            ok, why = self._run(pred, state)
            if not ok:
                return False, why
        return True, f"{lab['title']}: every task is complete and nothing else was disturbed"
