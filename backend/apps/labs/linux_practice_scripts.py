"""Graded shell-script practice tickets: three independent exercise modules per script, each behind its own subcommand."""
from __future__ import annotations

from apps.labs.provisioner.simulation import linux_labs as L
from apps.labs.provisioner.simulation.linux_script_labs import ScriptLabSpec, _make_setup
from apps.labs.provisioner.simulation.script_runner import ScriptCase

from .linux_practice_scripts_table import TABLE
from .linux_practice_shell_mods import MODS


def _script(name: str, mods: list, attr: str) -> str:
    parts = ["#!/usr/bin/env bash", f"# {name} SUBCOMMAND [ARGS...]   (the contract of each subcommand is in README.txt)", ""]
    for m in mods:
        parts += [getattr(m, attr), ""]
    parts += ["main() {", "  local cmd=${1:-}", "  [ $# -gt 0 ] && shift", "  case $cmd in"]
    parts += [f'    {m.cmd}) {m.cmd.replace("-", "_")}_cmd "$@" ;;' for m in mods]
    parts += [f'    *) echo "usage: {name} {{{"|".join(m.cmd for m in mods)}}} ..." >&2; exit 64 ;;', "  esac", "}", 'main "$@"', ""]
    return "\n".join(parts)


def _hidden(mods: list):
    def cases(rng):
        out = []
        for i, m in enumerate(mods, 1):
            for c in m.cases(rng):
                c = dict(c)
                files = dict(c.pop("files", {}))
                lib = c.pop("lib", None)
                if lib is not None:
                    files["../../lib/common.sh"] = lib  # next to the script, not in the directory it is started from
                cid = c.pop("id")
                args = c.pop("args")
                why = f"{m.cmd}: {cid.replace('-', ' ')}"
                out.append(ScriptCase(f"{m.cmd}-{cid}", f"t{i}", args=[m.cmd, *args], files=files, why=why, **c))
        out.append(ScriptCase("unknown", "constraint", args=["no-such-command"], rc=64, stderr_nonempty=True, why="an unknown subcommand still exits 64 with usage"))
        return out
    return cases


def _samples(mods: list):
    def samples(rng):
        out = {}
        for m in mods:
            first = m.cases(rng)[0]
            for rel, spec in first.get("files", {}).items():
                out[f"examples/{m.cmd}/{rel}"] = spec if isinstance(spec, str) else spec[0]
            if "lib" in first:
                out["lib/common.sh"] = first["lib"]
        return out or {"examples/README": "Run the script with the subcommands listed in README.txt.\n"}
    return samples


def _build(slug: str, difficulty: str, title: str, name: str, keys: list) -> L.Lab:
    mods = [MODS[k] for k in keys]
    readme = f"{name} SUBCOMMAND [ARGS...]\n\n" + "\n".join(f"  {m.contract}" for m in mods) + \
        "\n\n  An unknown subcommand prints usage on stderr and exits 64.\nEdit this file in place; Check Solution runs it against hidden inputs.\n"
    solution = _script(name, mods, "good")
    spec = ScriptLabSpec(script=name, starter=_script(name, mods, "bad"), readme=readme, cases=_hidden(mods), solution=solution, samples=_samples(mods))
    cmds = ", ".join(f"`{m.cmd}`" for m in mods)
    hints = [(0, f"Read README.txt, then try {cmds} of {name} by hand with awkward input (spaces, empty values, failing helpers) and compare with the contract."),
             (10, " ".join(f"{m.cmd}: {m.concept}" for m in mods)),
             (25, f"Constructs to use in {name}: " + "  ".join(f"{m.cmd}: {m.shape}" for m in mods)),
             (40, f"A correct version of the `{mods[0].cmd}` part of {name}:\n{mods[0].good}"),
             (60, f"Correct versions of the other parts of {name}:\n" + "\n".join(m.good for m in mods[1:]))]
    return L.Lab(
        slug=slug, tech="shell-script", title=title, difficulty=difficulty, minutes={"easy": 15, "medium": 25, "hard": 35}[difficulty],
        xp={"easy": 150, "medium": 250, "hard": 350}[difficulty], priority="Medium",
        summary=f"Repair the subcommands {cmds} of {name} so each behaves as README.txt says.",
        ticket=f"The team script {name} has defects reported by its users. " + " ".join(f"`{m.cmd}`: {m.symptom}." for m in mods),
        symptom=" ".join(f"`{m.cmd}`: {m.symptom}." for m in mods), objectives=[f"{m.cmd}: {m.contract.split(':', 1)[1].strip()}" for m in mods], hints=hints,
        solution=" ".join(f"{m.cmd}: {m.concept}" for m in mods) + "\n\n" + solution, tags=["bash", *[m.cmd for m in mods]],
        learn=[f"{m.name}: {m.concept}" for m in mods], setup=_make_setup(slug, spec),
        tasks=[L.Task(f"t{i}", f"`{m.cmd}` behaves as described ({m.name})", lambda st: (False, "script lab")) for i, m in enumerate(mods, 1)],
        constraint_text="Unknown subcommands still print usage and exit 64", constraint=lambda st: (True, ""), fix=[], script=spec, hostname="build-host-01",
        limits=["Scripts are run by real bash in an isolated sandbox with no network; only the files in your lab directory are staged.",
                "The terminal is a training shell: system commands such as systemctl are not available to a script you run here.",
                "Hidden test inputs change every session; matching the sample output is not enough."])


PRACTICE = {}
for _slug, (_difficulty, _title, _name, _keys) in TABLE.items():
    PRACTICE[_slug] = L.register(_build(_slug, _difficulty, _title, _name, _keys))
