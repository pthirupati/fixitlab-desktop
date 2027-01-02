"""Terminal labs for single topics of the developer, data and security technologies.

Each lab is a project folder on the build host, one or two modelled tools that read those files, and checks that run the
same evaluation the tool shows. The learner edits the files; the input data files must stay as they were.

Each lab says what its work is in the company (``change``): the class of the change its editable files are the live
settings of, or "" when the work is code, analysis or a plan and changes no running system. With ``apply`` the change is
running that command, not writing the files it reads. ``product_company`` takes the labs into the CMDB from here.
"""
from __future__ import annotations

from apps.labs.provisioner.simulation import linux_world

from .common import lab
from .kit import fail, install, ok, put, read, world

SLUGS: dict[str, str] = {}      # slug -> linked tutorial's technology
INFO: dict[str, dict] = {}      # slug -> tools on the host (scenario environment block), live files and change class
_TOOLS: dict[str, dict] = {}    # command name -> {slug: function}


def _register(name: str, slug: str, fn) -> None:
    table = _TOOLS.setdefault(name, {})
    if not table:
        old = linux_world.HANDLERS.get(name)

        def handler(shell, args, _old=old, _table=table, _name=name):
            data = world(shell.state, "dev")
            run = _table.get(data["lab"]) if data else None
            if run is None:
                return _old(shell, args) if _old else None
            if INFO[data["lab"]]["apply"] == _name:
                from apps.itsm.product_labs import apply_refusal

                if refusal := apply_refusal(shell.state):
                    return fail(refusal, 1)
            return run(shell.state, args)

        linux_world.HANDLERS[name] = handler
    table[slug] = fn


def write_cmd(path: str, text: str) -> str:
    """The shell command that writes `text` to `path` (no single quotes in the text)."""
    rows = text.rstrip("\n").split("\n")
    if any("'" in r for r in rows):
        raise ValueError(f"{path}: single quote in a written file")
    return "printf '%s\\n' " + " ".join(f"'{r}'" for r in rows) + f" > {path}"


def dlab(tech: str, slug: str, difficulty: str, title: str, *, ticket: str, symptom: str, files: dict, tools: dict,
         tasks: list, fix: list, hints: list, partial: list, learn: list, limits: str, change: str, apply: str = "",
         damage: list | None = None,
         editable: tuple = (), root: str = "/root/work") -> None:
    """`files` are relative to `root`; those not named in `editable` must be unchanged at the end."""
    paths = {p if p.startswith("/") else f"{root}/{p}": text if text.endswith("\n") or not text else text + "\n"
             for p, text in files.items()}
    mine = {p if p.startswith("/") else f"{root}/{p}" for p in editable}
    kept = {p: t for p, t in paths.items() if p not in mine}
    if not kept:
        raise ValueError(f"{slug}: no protected input file")

    def setup(state, _paths=paths, _bins=tuple(tools)):
        install(state, "dev", {"lab": slug}, _paths, bins=_bins)

    def unchanged(state, _kept=kept):
        changed = [p for p, t in _kept.items() if read(state, p) != t]
        return (not changed), ("these input files were changed, put them back: " + ", ".join(changed))

    SLUGS[slug] = tech
    INFO[slug] = {"tools": list(tools), "root": root, "change": change, "apply": apply, "live": sorted(mine)}
    for name, fn in tools.items():
        _register(name, slug, fn)
    lab(slug, tech, difficulty, title, summary=symptom, ticket=f"{ticket} Work in {root}.", symptom=symptom,
        objectives=[t for t, _ in tasks], hints=[*hints, " ; ".join(fix)], solution=" ".join(hints[-2:]),
        tags=[tech, *slug.split("-")[1:3]], learn=learn, setup=setup, tasks=tasks,
        constraint=("The input data of the ticket is unchanged", unchanged), fix=fix, limits=[limits], partial=partial,
        damage=damage or [[f"echo '# edited' >> {next(iter(kept))}"]])


def command_fail(msg: str, rc: int = 1):
    return fail(msg, rc)


__all__ = ["command_fail", "dlab", "fail", "ok", "put", "read", "write_cmd"]
