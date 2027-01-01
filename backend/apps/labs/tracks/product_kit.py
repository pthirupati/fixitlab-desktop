"""Product command-line labs: a technology's objects and settings, its own CLI subcommands, and state graders.

A lab declares the objects the product holds (`{kind: {name: {field: value}}}`), the subcommands that list, show and change
them, a check command that derives the outcome from those objects, and the tasks that read them.  Linux-terminal labs are
registered like the other tracks; `windows_product.py` registers the same declarations as PowerShell cmdlets.
"""
from __future__ import annotations

import copy

from apps.labs.provisioner.simulation import linux_labs, linux_world
from apps.labs.provisioner.simulation.lw_core import fail, lx, ok

from .common import lab
from .kit import install, world

KEY = "product"
SPECS: dict[str, dict] = {}  # slug -> declaration
OWN: set[str] = set()  # terminal labs whose text scripts/product_lab_authoring.py writes
TECHS = ("ai-infra", "ai-ml", "amd", "aws", "azure", "baremetal", "commvault", "dellemc", "gcp", "gpu", "linux", "netapp", "networking",
         "openstack", "rhel-linux", "terraform", "vmware", "windows")
NAME = "@name"
TRUE = ("true", "on", "yes", "enabled", "enable", "$true", "1")
FALSE = ("false", "off", "no", "disabled", "disable", "$false", "0")


# ---------------------------------------------------------------------------------------------- objects
def get(w: dict, path: str):
    """`kind/name/field`; the field is the last part, so names may contain slashes."""
    kind, _, rest = path.partition("/")
    name, _, field = rest.rpartition("/")
    return w.get(kind, {}).get(name, {}).get(field)


def holds(w: dict, cond) -> bool:
    """A condition: a function of the world, (path, expected), or a list of those."""
    if callable(cond):
        return bool(cond(w))
    if isinstance(cond, list):
        return all(holds(w, c) for c in cond)
    path, want = cond
    have = get(w, path)
    return bool(want(have)) if callable(want) else have == want


def explain(w: dict, cond) -> str:
    if isinstance(cond, list):
        return next((explain(w, c) for c in cond if not holds(w, c)), "")
    if callable(cond):
        return "the live state does not satisfy this yet"
    path = cond[0]
    have = get(w, path)
    return f"{path.replace('/', ' ')} is {_show(have) if have is not None else 'not there'}"


def _show(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, list):
        return ",".join(map(str, v)) or "-"
    return str(v) if v != "" else "-"


def render(name: str, obj: dict) -> str:
    return "\n".join([f"name: {name}", *[f"{k}: {_show(v)}" for k, v in obj.items()]])


def table(objs: dict) -> str:
    if not objs:
        return "(none)"
    cols = list(dict.fromkeys(k for o in objs.values() for k in o))
    rows = [["name", *cols], *[[n, *[_show(o.get(c, "")) for c in cols]] for n, o in objs.items()]]
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return "\n".join("  ".join(c.ljust(wd) for c, wd in zip(r, widths)).rstrip() for r in rows)


def coerce(field: str, raw, current, choices=None):
    """The typed value in the type the field already has; ValueError with the product's complaint otherwise."""
    words = raw if isinstance(raw, list) else [raw]
    if isinstance(current, list):
        value = [x for w in words for x in str(w).split(",") if x and x != "-"]
        bad = [x for x in value if choices and x not in choices]
    else:
        word = words[0]
        if isinstance(current, bool):
            low = str(word).lower()
            if low not in TRUE + FALSE:
                raise ValueError(f"{field}: '{word}' is not true or false")
            return low in TRUE
        if isinstance(current, int):
            try:
                value = int(str(word))
            except ValueError:
                raise ValueError(f"{field}: '{word}' is not a whole number") from None
        else:
            value = str(word)
        bad = [value] if choices and str(value) not in choices else []
    if bad:
        raise ValueError(f"{field}: '{bad[0]}' is not valid (choose from {', '.join(choices)})")
    return value


def apply(w: dict, verb: tuple, opts: dict, positional: list):
    """Run one verb. `opts` maps the declared option to the typed words (True for a bare switch). -> (ok, text | objects)"""
    op, words, kind = verb[0], verb[1], verb[2] if len(verb) > 2 else None
    if op == "run":
        return kind(w)
    declared = verb[3] if len(verb) > 3 else {}
    name_opts = [k for k, v in declared.items() if v == NAME]
    name = next((opts.pop(k) for k in name_opts if k in opts), None)
    if isinstance(name, list):
        name = name[0]
    if name is None and positional:
        name = positional.pop(0)
    if op == "do":
        return kind(w, name, opts)
    objs = w.setdefault(kind, {})
    if op == "list":
        return True, dict(objs)
    if op == "add":
        if not name:
            return False, "a name is required"
        if name in objs:
            return False, f"{name} already exists"
        obj = copy.deepcopy(verb[4] if len(verb) > 4 else {})
    else:
        if name is None and len(objs) == 1:
            name = next(iter(objs))
        if name not in objs:
            return (False, f"{name or 'a name'}: not found") if name else (False, "a name is required")
        obj = objs[name]
    if op == "show":
        return True, {name: obj}
    if op == "del":
        del objs[name]
        return True, f"{name} deleted"
    if not opts and op == "set":
        return False, "nothing to change; give at least one of " + " ".join(k for k, v in declared.items() if v != NAME)
    staged = {}
    for key, raw in opts.items():
        spec = declared[key]
        field, choices = spec if isinstance(spec, tuple) else (spec, None)
        try:
            staged[field] = coerce(field, raw, obj.get(field), choices)
        except ValueError as exc:
            return False, str(exc)
    obj.update(staged)
    if op == "add":
        objs[name] = obj
    return True, f"{name} {'created' if op == 'add' else 'updated'}"


# ---------------------------------------------------------------------------------------------- Linux terminal
def _usage(verbs: list, name: str) -> str:
    out = []
    for v in verbs:
        if v[1].split()[0] == name:
            flags = [f"{k} <{'name' if f == NAME else (f[0] if isinstance(f, tuple) else f)}>" for k, f in (v[3] if len(v) > 3 else {}).items()]
            tail = " [NAME]" if v[0] in ("show", "set", "add", "del") and NAME not in (v[3] if len(v) > 3 else {}).values() else ""
            out.append("  " + " ".join([v[1] + tail, *flags]))
    return "usage:\n" + "\n".join(out)


def _parse(args: list, declared: dict):
    opts, positional, i = {}, [], 0
    while i < len(args):
        a = args[i]
        if a.startswith("-") and len(a) > 1 and not a[1].isdigit():
            key, eq, val = a.partition("=")
            if key not in declared:
                raise ValueError(f"unrecognized arguments: {key}")
            values = [val] if eq else []
            while not eq and i + 1 < len(args) and not (args[i + 1].startswith("-") and len(args[i + 1]) > 1 and not args[i + 1][1].isdigit()):
                i += 1
                values.append(args[i])
            spec = declared[key]
            opts[key] = True if not values else values[0] if len(values) == 1 else values
        else:
            positional.append(a)
        i += 1
    return opts, positional


def _dispatch(state, data: dict, name: str, args: list):
    spec = SPECS[data["slug"]]
    verbs = spec["verbs"]
    for verb in sorted(verbs, key=lambda v: -len(v[1].split())):
        words = verb[1].split()
        if words[0] != name or args[:len(words) - 1] != words[1:]:
            continue
        declared = verb[3] if len(verb) > 3 else {}
        rest = args[len(words) - 1:]
        if "--help" in rest or "-h" in rest:
            return ok(_usage(verbs, name))
        try:
            opts, positional = _parse(rest, declared)
        except ValueError as exc:
            return fail(f"{name}: error: {exc}\n{_usage(verbs, name)}", 2)
        good, out = apply(data["w"], verb, opts, positional)
        if good and verb[0] not in ("list", "show", "run"):
            data["dirty"] = True  # the company view re-reads the lab after this line (apps.itsm.product_labs)
        if isinstance(out, dict):
            out = table(out) if verb[0] == "list" else "\n".join(render(n, o) for n, o in out.items())
        return ok(out) if good else fail(out if verb[0] == "run" else f"{name}: error: {out}")
    return ok(_usage(verbs, name)) if not args or args[0] in ("help", "--help", "-h") else fail(f"{name}: unknown command '{' '.join(args)}'\n{_usage(verbs, name)}", 2)


def _register_command(name: str) -> None:
    current = linux_world.HANDLERS.get(name)
    if getattr(current, "_product", False):
        return

    def handler(shell, args):
        data = world(shell.state, KEY)
        if data is None or not any(v[1].split()[0] == name for v in SPECS[data["slug"]]["verbs"]):
            return current(shell, args) if current else None
        return _dispatch(shell.state, data, name, list(args))

    handler._product = True
    linux_world.HANDLERS[name] = handler


# ---------------------------------------------------------------------------------------------- declaring a lab
def full_hints(hints: list, start: str) -> list:
    """Three short authored nudges, each made a whole instruction (scripts/lint_scenarios.py wants 40 characters)."""
    more = (f"Start with {start}.", "Compare that with what the ticket asks for.", "Change one thing at a time and check the result.")
    return [h if len(h) >= 40 else f"{h} {tail}" for h, tail in zip(hints, more, strict=True)]


def plab(tech: str, slug: str, difficulty: str, title: str, *, ticket: str, symptom: str, goal: str, world: dict, verbs: list,
         tasks: list, keep: tuple, fix: list, damage: list, hints: list, learn: list, partial: list | None = None, limits: tuple = (),
         disks: tuple = ()):
    """`tasks` is [(text, condition)], `keep` is (text, condition), `hints` three strings from a nudge to the object to change."""
    SPECS[slug] = {"tech": tech, "verbs": verbs, "world": world, "symptom": symptom, "text": " ".join((ticket, symptom, goal)), "fix": fix}
    OWN.add(slug)
    commands = list(dict.fromkeys(v[1].split()[0] for v in verbs))
    for name in commands:
        _register_command(name)
    shown = ", ".join(f"`{c}`" for c in commands)
    changing = [v[1] for v in verbs if v[0] in ("set", "add", "del", "do")]

    def setup(state):
        install(state, KEY, {"slug": slug, "w": world}, bins=tuple(commands))
        for dev in disks:  # blank disks the ticket names, so lsblk shows them
            lx(state).setdefault("blk", {})[dev] = {"fstype": "", "size_kb": 100 * 1024 * 1024, "uuid": "", "label": "", "files": {}}

    def check(cond):
        def run(state):
            data = _world(state)
            return (True, "") if holds(data, cond) else (False, explain(data, cond))
        return run

    def _world(state):
        return _lookup(state, KEY)["w"]

    lab(slug, tech, difficulty, title, summary=goal, ticket=f"{ticket} Work from the terminal with {shown}; `{commands[0]} help` lists the subcommands.",
        symptom=symptom, objectives=[t for t, _ in tasks],
        hints=[*full_hints(hints, f"`{commands[0]} help`"), "The subcommands that change something here: " + "; ".join(f"`{c}`" for c in changing) + ".", "Commands: " + "; ".join(fix)],
        solution="Commands: " + "; ".join(fix), tags=[tech, *slug.split("-")[1:3]], learn=learn, setup=setup,
        tasks=[(t, check(c)) for t, c in tasks], constraint=(keep[0], check(keep[1])), fix=fix,
        limits=[f"{shown} model a documented subset of the product: only what `{commands[0]} help` lists exists, results are computed from the "
                "lab's own objects, and no real service is contacted.", *limits],
        partial=partial if partial is not None else [fix[:1]], damage=damage)


_lookup = world  # `plab` has a parameter of the same name


def slugs(tech: str) -> set:
    """The product terminal labs of one technology (they live beside that technology's console labs)."""
    return {s for s in OWN if linux_labs.LABS[s].tech == tech}


def verdict(cond: bool, good: str, bad: str) -> tuple:
    """The (worked, output) pair a check command returns."""
    return (True, good) if cond else (False, bad)
