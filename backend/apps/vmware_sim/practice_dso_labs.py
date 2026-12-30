"""Registers the file-graded repair labs in the workbench: each lab is three independent modules from its technology's pool.

`practice_dso_map.MAP` (slug -> (technology, module keys)) is written by scripts/practice_devsecops_authoring.py.
"""

from __future__ import annotations

from . import practice_dso_kit as kit
from .practice_dso_ansible import MODS as ANSIBLE
from .practice_dso_ansible import TOPICS as ANSIBLE_TOPICS
from .practice_dso_devops import MODS as DEVOPS
from .practice_dso_devops import TOPICS as DEVOPS_TOPICS
from .practice_dso_gitops import MODS as GITOPS
from .practice_dso_gitops import TOPICS as GITOPS_TOPICS
from .practice_dso_map import MAP
from .practice_dso_security import MODS as SECURITY
from .practice_dso_security import TOPICS as SECURITY_TOPICS
from .practice_dso_soc import MODS as SOC
from .practice_dso_soc import TOPICS as SOC_TOPICS
from .practice_dso_supply import MODS as SUPPLY
from .practice_dso_supply import TOPICS as SUPPLY_TOPICS
from .secops_labs import META, register_lab

POOLS = {"devops": DEVOPS, "gitops": GITOPS, "ansible": ANSIBLE, "devsecops-supplychain": SUPPLY, "security": SECURITY, "soc": SOC}
TOPICS = {"devops": DEVOPS_TOPICS, "gitops": GITOPS_TOPICS, "ansible": ANSIBLE_TOPICS, "devsecops-supplychain": SUPPLY_TOPICS,
          "security": SECURITY_TOPICS, "soc": SOC_TOPICS}
MODS = {tech: {m.key: m for m in pool} for tech, pool in POOLS.items()}

# technology -> (console command, what the command stands for)
TOOL = {"devops": ("pipeline", "release readiness checks over the delivery files"),
        "gitops": ("reconcile", "a controller reconcile and policy pass over the repository"),
        "ansible": ("ansible-lint", "lint and dry-run rules over the automation content"),
        "devsecops-supplychain": ("ci", "the supply-chain gates of the build pipeline"),
        "security": ("audit", "the host and service hardening audit"),
        "soc": ("detect", "the detection and case-quality tests")}


def limitations(tech: str) -> list[str]:
    return [f"The console runs {TOOL[tech][1]} with a deterministic model that reads your files; nothing is executed against a real system.",
            "Only the behaviour named in the tasks is judged; wording, ordering and comments are free."]


def ticket(mods: list) -> str:
    return "Three problems were reported on this project. " + " ".join(f"({i}) {m.sym}" for i, m in enumerate(mods, 1))


def title(mods: list) -> str:
    a, b, c = (m.name for m in mods)
    return f"{a[0].upper()}{a[1:]}, {b} and {c}"


def _checker(tech: str, keys: tuple):
    def run(state: dict, args: list) -> tuple[int, str]:
        rows, bad = [], 0
        for key in keys:
            mod = MODS[tech][key]
            why = kit.problem(mod, state["files"])
            bad += bool(why)
            rows.append(f"FAIL  {mod.path}: {why}" if why else f"PASS  {mod.path}")
        rows.append(f"{len(keys) - bad} passed, {bad} failed")
        return (1 if bad else 0), "\n".join(rows)
    return run


def _need(mod):
    def pred(state: dict) -> tuple[bool, str]:
        why = kit.problem(mod, state["files"])
        return not why, why or ""
    return pred


def _keep(mod):
    def pred(state: dict) -> tuple[bool, str]:
        why = kit.problem(mod, state["files"], keep_only=True)
        return not why, f"collateral damage: {why}" if why else ""
    return pred


for _slug, (_tech, _keys) in MAP.items():
    _mods = [MODS[_tech][k] for k in _keys]
    _cmd, _what = TOOL[_tech]
    _files = {m.path: m.bad for m in _mods}
    _files["README.md"] = (f"# {title(_mods)}\n\n" + "\n".join(f"- {m.path}: {m.sym}" for m in _mods)
                           + f"\n\nRun `{_cmd}` in the console to see {_what}.\n")
    register_lab(
        _slug, tech=_tech, title=title(_mods), ticket=ticket(_mods), files=_files, readonly=("README.md",),
        tasks=[(f"t{i}", m.task, f"Edit {m.path}: {m.look}", _need(m)) for i, m in enumerate(_mods, 1)],
        constraints=[_keep(m) for m in _mods], limits=limitations(_tech),
        commands={_cmd: (_checker(_tech, tuple(_keys)), f"run {_what}")}, toolbar=((f"Run {_cmd}", _cmd),),
        open_file=_mods[0].path, grading=f"Your files are read by {_what}; all three tasks must hold and nothing else may be removed.")
    META[_slug]["modular"] = True

SLUGS = tuple(MAP)


def reference_files(slug: str) -> dict:
    tech, keys = MAP[slug]
    return {MODS[tech][k].path: MODS[tech][k].good for k in keys}
