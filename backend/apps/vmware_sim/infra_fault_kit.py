"""Parameterised fault families for the combined-ticket labs of NetApp, Dell EMC, Commvault and the data centre.

A family plants one kind of fault in the engine's own world model; each variant plants it on different objects. Every
check is a predicate over the live simulator state (false after setup, true after the work), ``keep`` predicates are the
things the learner must not break, and ``steps`` is the reference solution as engine actions. The faults are not labs of
their own: ``practice_composites`` uses them as parts of combined-ticket labs (see ``scripts/retopic_composites.py``).
All of it is simulated product behaviour, not the products themselves.
"""
from __future__ import annotations

from collections import ChainMap
from dataclasses import dataclass
from functools import lru_cache

LIMITS = {
    "netapp": "A training model of an ONTAP cluster and System Manager, not NetApp software: objects and relationships are modelled state, not real data paths.",
    "dellemc": "A training model of Dell EMC management consoles (PowerMax, PowerStore, Data Domain), not Dell software: nothing was compared with a live array.",
    "commvault": "A training model of a CommCell, not Commvault software: job timelines are seconds and only the configuration consequences a lab needs are modelled.",
    "datacenter": "A model of a data-centre floor, not measurements from real hardware: electrical, optical and mechanical behaviour is simplified to component state.",
}
ENVIRONMENT = {
    "netapp": "The training ONTAP cluster fixitlab-cluster (node-01 and node-02). Work in ONTAP System Manager or its clustershell.",
    "dellemc": "The training Dell EMC estate (PowerMax array, DR array, PowerStore, Data Domain). Work in the Unisphere console.",
    "commvault": "The training CommCell fixitlab-cc with its MediaAgents and libraries. Work in Command Center.",
    "datacenter": "The training hall fixitlab-dc1 (racks R01-R10). Work in the data-centre console.",
}


@dataclass
class Fault:
    key: str
    engine: str
    topic: str
    family: str
    title: str
    ticket: str
    goal: str
    fix: str
    look: str
    approach: str
    learn: str
    setup: object
    tasks: list        # [(id, outcome, instruction, predicate(state) -> (ok, why))]
    constraints: list  # [predicate(state) -> (ok, why)]
    steps: list        # [(action, payload or callable(state) -> payload)]


FAULTS: dict[str, Fault] = {}


def _bind_check(pred, v, why):
    def check(state):
        try:
            ok = bool(pred(state, v))
        except (KeyError, IndexError, TypeError, ValueError, AttributeError, StopIteration):
            ok = False
        return ok, "" if ok else why
    return check


def _instruction(text: str) -> str:
    """A task instruction long enough to say what it is for."""
    return text if len(text) > 20 else f"{text} to close this ticket"


def family(engine: str, topic: str, name: str, variants: list[dict], *, title: str, ticket: str, goal: str, fix: str,
           look: str, approach: str, learn: str, setup, checks: list, steps, keep: list = ()) -> None:
    """Register every variant of one fault family. All text is ``str.format``-ed with the variant's parameters."""
    for i, v in enumerate(variants, 1):
        key = f"tf-{engine}-{topic}-{name}-{i}"
        if key in FAULTS:
            raise ValueError(f"duplicate fault {key}")

        def fmt(text, v=v):
            return text.format(**v)
        FAULTS[key] = Fault(
            key, engine, topic, f"{topic}/{name}", fmt(title), fmt(ticket), fmt(goal), fmt(fix), fmt(look), fmt(approach), fmt(learn),
            setup=(lambda state, v=v: setup(state, v)),
            tasks=[(tid, fmt(outcome), _instruction(fmt(do)), _bind_check(pred, v, fmt(why))) for tid, outcome, do, pred, why in checks],
            constraints=[_bind_check(pred, v, fmt(why)) for pred, why in keep],
            steps=steps(v))


@lru_cache(maxsize=None)
def load(engine: str) -> dict[str, Fault]:
    """The faults of one engine (importing its family module registers them)."""
    import importlib
    importlib.import_module(f"apps.vmware_sim.{engine}_topic_faults")
    return {k: f for k, f in FAULTS.items() if f.engine == engine}


def fault(key: str) -> Fault:
    return load(key.split("-")[1])[key]


def validator(f: Fault):
    def validate(state):
        for check in [t[3] for t in f.tasks] + f.constraints:
            ok, why = check(state)
            if not ok:
                return False, why
        return True, f"{f.title}: done"
    return validate


def netapp_parts(labs: dict, tasks: dict, outcomes: dict, keys: list[str]):
    """Views of the (labs, tasks, outcomes) tables that also resolve the fault parts named in ``keys``.

    Writes go to the original table, so a composite registered through a view lands there and the fault parts do not.
    """
    mine = [fault(k) for k in keys if k.startswith("tf-")]
    return (ChainMap(labs, {f.key: (f.setup, validator(f)) for f in mine}),
            ChainMap(tasks, {f.key: [(tid, do, pred) for tid, _o, do, pred in f.tasks] for f in mine}),
            ChainMap(outcomes, {f.key: {tid: o for tid, o, _d, _p in f.tasks} for f in mine}))


def part(key: str) -> dict:
    """The fault as a graded-lab part (Dell EMC, Commvault, data-centre tables)."""
    f = fault(key)
    return {"title": f.title, "ticket": f.ticket, "setup": f.setup, "tasks": f.tasks, "constraints": f.constraints,
            "limitations": [LIMITS[f.engine]]}


def solve(engine_module, session_id: str, f: Fault) -> None:
    """Run the reference steps through the engine's own action path; used by the tests and verify_labs."""
    engine_module.apply_action(session_id, "login", {"user": "admin"})
    for action, payload in f.steps:
        if callable(payload):
            payload = payload(engine_module._load(session_id)["state"])
        res = engine_module.apply_action(session_id, action, dict(payload))
        assert res.get("ok"), (f.key, action, payload, res)
        if action == "run_backup" or action == "run_restore":
            _finish_jobs(engine_module, session_id)


def _finish_jobs(engine_module, session_id: str) -> None:
    """Age unfinished Commvault jobs past their simulated run time."""
    for _ in range(2):
        entry = engine_module._load(session_id)
        engine_module._advance_jobs(entry["state"])
        for job in entry["state"]["jobs"]:
            if job["status"] in ("pending", "running"):
                job["started_ts"] -= 60
        engine_module._advance_jobs(entry["state"])
        engine_module._save(session_id, entry)


def scenario(f: Fault) -> dict:
    """The fault described in the shape of a single-fault scenario, for the combined-lab writer."""
    return {
        "title": f.title, "summary": f.goal, "difficulty": "medium", "time_limit": 900, "estimated_minutes": 15,
        "description": f"SYMPTOM: {f.ticket} OBJECTIVE: {f.goal} ENVIRONMENT: {ENVIRONMENT[f.engine]} LIMITATIONS: {LIMITS[f.engine]}",
        "initial_state": f.ticket, "objectives": [t[1] for t in f.tasks],
        "hints": [{"content": f.look}, {"content": f.approach}, {"content": f.approach}, {"content": f.fix}],
        "what_you_will_learn": [f.learn], "solution": {"summary": f.fix, "files_changed": [], "commands_run": [f.fix]},
        "solution_explanation": f"{f.approach} {f.fix}",
        "tags": ["fix", f.engine, f.topic],
        "tasks": [{"id": tid, "title": o, "description": do, "background": f.learn,
                   "validation": {"type": "custom_script", "script": "check.sh", "error_message": do}} for tid, o, do, _p in f.tasks],
    }
