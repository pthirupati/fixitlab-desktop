"""Registration and grading helpers of the cyber range labs (technology `cybersecurity`).

A lab is registered once, here, with everything a learner reads (ticket, tasks, hints, solution) and everything that proves
it (`fix`, the documented answer, and `shortcuts`, plausible wrong answers that must fail). `scripts/secrange_lab_author.py`
writes scenarios/cybersecurity/<slug>/ from `SPECS`; `tests/test_secrange_labs.py` proves each lab.

Grading is on the state of the session: what was blocked, disabled, patched or changed, and structured values in report.yml.
Free prose is never graded.
"""

from __future__ import annotations

from . import secrange_tools as tools
from .secops_labs import register_lab

SPECS: dict = {}
TECH = "cybersecurity"
HINT_COSTS = (0, 10, 20, 35, 50)
COMMON_LIMITS = [
    "The estate, its logs, traffic and accounts are invented and held in the lab session; no command reaches a real network or host.",
    "The console tools are modelled after common security tools but are not those products; unsupported options are refused.",
]


def lab(slug: str, *, title: str, ticket: str, area: str, difficulty: str, minutes: int, xp: int, summary: str,
        hints: list, solution: str, learn: list, tags: list, tasks: list, world, tools_used: tuple, fix: dict,
        files: "dict | None" = None, readonly: tuple = (), open_file: str = "report.yml", constraints: tuple = (),
        limits: tuple = (), extra_commands: "dict | None" = None, toolbar: tuple = (), shortcuts: tuple = ()) -> None:
    """`fix` is {"commands": [...], "files": {...}, "files_first": bool, "after": [...]}: commands run before the files unless
    files_first; `after` are commands typed once both are done (a retest)."""
    if len(hints) != len(HINT_COSTS):
        raise ValueError(f"{slug}: needs {len(HINT_COSTS)} hints")
    if len(tasks) < 3:
        raise ValueError(f"{slug}: needs at least three tasks")
    commands = {name: tools.TOOLS[name] for name in tools_used}
    commands.update(extra_commands or {})
    limitations = list(limits) + COMMON_LIMITS
    register_lab(slug, tech=TECH, title=title, ticket=ticket, files=dict(files or {}), readonly=tuple(readonly), tasks=list(tasks),
                 constraints=list(constraints), limits=limitations, commands=commands, toolbar=tuple(toolbar), open_file=open_file,
                 grading="the state of the simulated estate and the values in your files", world=world)
    SPECS[slug] = {
        "title": title, "ticket": ticket, "area": area, "difficulty": difficulty, "minutes": minutes, "xp": xp,
        "summary": summary, "hints": list(hints), "solution": solution, "learn": list(learn), "tags": list(tags),
        "tasks": [(t[0], t[1], t[2]) for t in tasks], "limitations": limitations,
        "fix": {"files": dict(fix.get("files") or {}), "commands": list(fix.get("commands") or []),
                "files_first": bool(fix.get("files_first")), "after": list(fix.get("after") or [])},
        "shortcuts": [dict(s) for s in shortcuts], "tools": list(commands),
    }


# ── reading the learner's files ──────────────────────────────────────────────

def load_yaml(state: dict, path: str) -> "tuple[dict | None, str]":
    import yaml
    try:
        data = yaml.safe_load(state["files"].get(path, ""))
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        return None, f"{path} is not valid YAML" + (f" near line {mark.line + 1}" if mark else "")
    if not isinstance(data, dict):
        return None, f"{path} must be a set of `key: value` lines"
    return data, ""


def norm(value) -> str:
    return str("" if value is None else value).strip().lower()


def as_set(value) -> set:
    """A YAML list, or a comma separated string, as a set of lower-case strings."""
    if value is None:
        return set()
    items = value if isinstance(value, list) else str(value).split(",")
    return {norm(i) for i in items if norm(i)}


def clock(value) -> str:
    """HH:MM. YAML reads an unquoted 14:05 as the number 845, so numbers are turned back into a time."""
    if isinstance(value, int) and not isinstance(value, bool):
        return "%02d:%02d" % divmod(value, 60)
    return norm(value)[:5]


def answers(path: str = "report.yml", **expected):
    """A task predicate: every named key of the report holds the expected value.

    A set means "these items in any order", a list of alternatives is written as a tuple, `clock:HH:MM` is a time.
    """
    def pred(state: dict) -> tuple:
        data, err = load_yaml(state, path)
        if data is None:
            return False, err
        for key, want in expected.items():
            got = data.get(key)
            if got is None or norm(got) == "":
                return False, f"{path}: `{key}` is still empty"
            if isinstance(want, set):
                have = as_set(got)
                if have != want:
                    missing, extra = len(want - have), len(have - want)
                    return False, f"{path}: `{key}` is not right yet ({missing} missing, {extra} that do not belong)"
            elif isinstance(want, tuple):
                if norm(got) not in want:
                    return False, f"{path}: `{key}` does not match the evidence"
            elif want.startswith("clock:"):
                if clock(got) != want[6:]:
                    return False, f"{path}: `{key}` does not match the evidence (write HH:MM in UTC)"
            elif norm(got) != want:
                return False, f"{path}: `{key}` does not match the evidence"
        return True, ""
    return pred


def all_of(*preds):
    def pred(state: dict) -> tuple:
        for p in preds:
            ok, why = p(state)
            if not ok:
                return False, why
        return True, ""
    return pred


def check(condition_fn, why: str):
    """A predicate from a boolean function of the state."""
    def pred(state: dict) -> tuple:
        return (True, "") if condition_fn(state) else (False, why)
    return pred


def blocked(state: dict) -> set:
    return set(state["world"]["blocked"])


def isolated(state: dict) -> set:
    return set(state["world"]["isolated"])


def only_blocked(*allowed: str):
    """Constraint: nothing outside `allowed` is on the block list."""
    def pred(state: dict) -> tuple:
        extra = sorted(blocked(state) - set(allowed))
        return (not extra), "the block list also cuts off traffic that is not part of the incident: " + ", ".join(extra)
    return pred


def only_isolated(*allowed: str):
    def pred(state: dict) -> tuple:
        extra = sorted(isolated(state) - set(allowed))
        return (not extra), "hosts that are not affected were taken off the network: " + ", ".join(extra)
    return pred
