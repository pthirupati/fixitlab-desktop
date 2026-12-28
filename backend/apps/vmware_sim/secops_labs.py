"""Registry and builders for the graded security-workbench labs (technologies `security`, `devsecops-supplychain` and
`cybersecurity`).

    LABS   graded_labs.LabSet - slug -> title, ticket, setup, tasks, constraints, limitations (shared contract)
    META   slug -> console commands, toolbar buttons, technology and grading blurb (engine/front-end presentation)

Families (imported lazily by the LabSet): `secops_labs_code` (8 vulnerable-code remediation labs graded in the sandbox),
`secops_labs_infra` (TLS, IAM, secrets-in-history, CSP/headers) and `secops_labs_pipe` / `secops_labs_pipe2` (12 DevSecOps
supply-chain pipeline labs), and `secrange_labs` (the cyber range). Slugs: `sec-*`, `dso-*` and `cyr-*`.
"""

from __future__ import annotations

from typing import Callable

from . import graded_labs

LABS = graded_labs.LabSet("secops", families=("secops_labs_code", "secops_labs_code2", "secops_labs_infra", "secops_labs_pipe", "secops_labs_pipe2",
                                                          "secops_labs_code3", "secops_labs_code4", "secops_labs_pipe3", "secops_labs_pipe4", "secops_labs_infra2",
                                                          "practice_dso_labs", "practice_java_labs",
                                                          "secrange_labs"))
META: dict[str, dict] = {}

Cmd = Callable[[dict, list], "tuple[int, str]"]


def register_lab(slug: str, *, tech: str, title: str, ticket: str, files: dict, readonly: tuple = (), tasks: list,
                 constraints: list | None = None, limits: list | None = None, commands: dict | None = None,
                 toolbar: tuple = (), open_file: str = "", grading: str = "", world: Callable[[], dict] | None = None) -> None:
    """Register one lab. `commands` maps name -> (fn(state, args) -> (rc, out), help text)."""
    def setup(state: dict) -> None:
        state["files"] = dict(files)
        state["readonly"] = list(readonly)
        state["active_file"] = open_file or next((p for p in files if p not in readonly), "")
        state["world"] = world() if world else {}
        state["events"], state["console"], state["seq"] = [], [], 0

    LABS.register(slug, title=title, ticket=ticket, setup=setup, tasks=tasks, constraints=constraints, limitations=limits or [])
    META[slug] = {"tech": tech, "commands": commands or {}, "toolbar": list(toolbar), "open": open_file, "grading": grading}


def lab_slugs(tech: str | None = None) -> list[str]:
    LABS._load()
    # the three-module repair labs (practice_dso_labs) have their own tests and are not part of this hand-written catalogue
    return [s for s in LABS.labs if not META[s].get("modular") and (tech is None or META[s]["tech"] == tech)]
