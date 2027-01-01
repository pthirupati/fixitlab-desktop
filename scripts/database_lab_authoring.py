#!/usr/bin/env python3
"""Write scenario.yaml + check.sh for the real SQL labs of the sqlite, mysql, postgresql and database technologies,
and retire the template clones they replace.

Specs live in scripts/database_specs_<tech>.py (a `LABS` list, see database_lab_common.LAB_KEYS). The grader is the generic
`sql` coding runtime (apps/labs/code_exec.py): read-only fixture files + the learner's solution.sql on a fresh SQLite database,
then hidden Python tests on rows / schema / constraints / EXPLAIN QUERY PLAN. Run with backend/.venv/bin/python.

  python scripts/database_lab_authoring.py            # write labs and retire clones
  python scripts/database_lab_authoring.py --labs     # only write the labs
  python scripts/database_lab_authoring.py --retire   # only retire the clones
"""
from __future__ import annotations

import glob
import importlib
import pathlib
import re
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCEN = ROOT / "scenarios"
sys.path.insert(0, str(ROOT / "scripts"))

TECHS = {
    "sqlite": ("database_specs_sqlite", "sqlite-embedded-zero-hero", "SQLite"),
    "mysql": ("database_specs_mysql", "mysql-dba-zero-hero", "MySQL"),
    "postgresql": ("database_specs_pg", "postgresql-dba-zero-hero", "PostgreSQL"),
    "database": ("database_specs_database", "database-engineering-zero-hero", "database administration"),
}
# Extra spec modules per technology (admin / operations labs that run on the dialect layer in backend/apps/labs/sql_dialect.py).
EXTRA = {
    "sqlite": ["database_specs_sqlite_ops"],
    "mysql": ["database_specs_mysql_ops", "database_specs_mysql_ops2"],
    "postgresql": ["database_specs_pg_ops", "database_specs_pg_ops2"],
    "database": ["database_specs_database_ops", "database_specs_database_ops2"],
}
STUB = "#!/usr/bin/env bash\n# coding_mode lab - graded by hidden_tests via /code-validate/\nexit 0\n"

RETIRE_ACADEMY = (
    "Template clone whose grader only checked that a service was running (`systemctl is-active <service>`); the same fixed fault for "
    "every title, so a bare `systemctl start` passed all of them. Replaced by the real SQL labs graded on rows, schema and query plans "
    "(my-*, pgx-*, dbx-*, sq-*); see docs/implementation-progress.md."
)
RETIRE_STUB = (
    "Placeholder shared by 35 scenarios per technology: an identical starter that raises NotImplementedError and a single test that "
    "can never pass, so the lab was unsolvable and distinct only by its title. Replaced by the real SQL labs; see docs/implementation-progress.md."
)


def _lit(dumper, data):
    if "\n" in data:
        return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|")
    return dumper.represent_scalar("tag:yaml.org,2002:str", data)


yaml.add_representer(str, _lit, Dumper=yaml.SafeDumper)


def description(lab: dict, label: str) -> str:
    return (
        f"CONTEXT: {lab['title']}. A team runs this {label} workload and has raised a ticket; the on-call engineer (you) fixes it in the SQL editor.\n\n"
        f"ENVIRONMENT: FixitLab SQL editor. {lab['engine']}\n\n"
        f"SYMPTOM / STARTING STATE: {lab['symptom']}\n\n"
        f"OBJECTIVE: {lab['summary']}\n\n"
        "VERIFY: Check Solution applies your script to a fresh database and runs visible and hidden tests against the result "
        "(rows, constraints, indexes, query plans). Any correct SQL passes: the grader checks behaviour, not wording, and a shortcut "
        "such as deleting data or dropping a constraint fails the tests.\n\n"
        "LIMITATIONS: " + " ".join(lab["limits"])
    )


def _hint_texts(lab: dict, entry: str) -> list:
    """Admin labs: make sure the last hint names the file the fix goes into (the static gate checks hints against the solution's identifiers)."""
    hints = list(lab["hints"])
    if lab.get("_extra") and not any(entry in h for h in hints):
        hints[-1] = hints[-1].rstrip() + f" Write the statements in {entry} and use Run to check each one."
    return hints


def _solution_block(lab: dict, entry: str) -> dict:
    """The scenario's `solution` record. Admin labs (the EXTRA spec modules) record the commands of the reference fix so the
    hints can be checked against real identifiers; the first-wave labs keep their original, generic record."""
    base = {"summary": f"Complete {entry} so every visible and hidden test passes.", "files_changed": [entry], "commands_run": [],
            "reference_docs": TECHS[lab["tech"]][1]}
    if not lab.get("_extra"):
        return base
    sol = lab["solution"] if isinstance(lab["solution"], dict) else {entry: lab["solution"]}
    cmds = []
    for path, text in sol.items():
        for line in text.splitlines():
            line = line.strip()
            if line and not line.startswith("--") and not line.startswith("#"):
                cmds.append(line[:110])
    base["files_changed"] = list(sol)
    base["commands_run"] = cmds[:14]
    return base


def task_line(text: str) -> str:
    """The task itself, from the OBJECTIVE paragraph of the description, as the first objective."""
    m = re.search(r"OBJECTIVE:\s*(.*?)(?:\n\s*\n|\n\s*(?:1\.|[-*] )|\n(?:VERIFY|HOW IT|LIMITATIONS)|$)", text, re.S)
    out = ""
    for part in re.split(r"(?<=[.!?])\s+(?=[A-Z`])", " ".join(m.group(1).split())) if m else []:
        if out and len(out) + len(part) > 220:
            break
        out = f"{out} {part}".strip()
        if re.search(r"\w\(|`|\b(SELECT|view|table|query)\b", out) and len(out) >= 60:
            break
    out = out.rstrip(" :")
    return out if 25 <= len(out) <= 320 else "Complete solution.sql so the visible tests pass"


def build(lab: dict, free: bool) -> dict:
    label = TECHS[lab["tech"]][2]
    dialect = lab.get("dialect")
    tests_v = [{"name": n, "code": c} for n, c in lab["visible"]]
    tests_h = [{"name": n, "code": c} for n, c in lab["hidden"]]
    files = [{"path": f["path"], "content": f["content"], "readonly": bool(f.get("readonly"))} for f in lab["files"]]
    entry = next(f["path"] for f in lab["files"] if not f.get("readonly") and f["path"].endswith(".sql"))
    ro = [f["path"] for f in lab["files"] if f.get("readonly")]
    cfg = [f["path"] for f in lab["files"] if not f.get("readonly") and not f["path"].endswith(".sql")]
    note = f"\n\n{', '.join(ro)} {'is' if len(ro) == 1 else 'are'} read-only and applied before your script. Edit {entry}, use Run to see what each statement returns, then Check Solution to grade it." if ro else f"\n\nEdit {entry}, use Run to see what each statement returns, then Check Solution to grade it."
    if dialect:
        note += ("\n\nThis lab runs on the " + ("MySQL" if dialect == "mysql" else "PostgreSQL") + " dialect layer (a stand-in on SQLite, see LIMITATIONS): admin statements such as SHOW, SET GLOBAL, KILL, GRANT and "
                 "the server's shell escape work against a modelled server. Use the SQL Console tab to explore interactively." +
                 (f" {', '.join(cfg)} {'is a configuration file' if len(cfg) == 1 else 'are configuration files'} the modelled server reads when it restarts or reloads." if cfg else ""))
    return {
        "title": lab["title"],
        "slug": lab["slug"],
        "technology": lab["tech"],
        "category": "Fix",
        "difficulty": lab["difficulty"],
        "scenario_type": "fix",
        "lab_mode": "simulation",
        "simulation_type": "database",
        "time_limit": lab["minutes"] * 60,
        "max_score": 100,
        "is_free": free,
        "infrastructure_type": "docker",
        "jira_priority": {"easy": "Low", "medium": "Medium", "hard": "High"}.get(lab["difficulty"], "Medium"),
        "description": description(lab, label),
        "objectives": [
            task_line(description(lab, label)),
            "Pass Check Solution: hidden tests run your SQL against data you have not seen",
        ] + [f"Learn to: {x[0].lower() + x[1:]}" for x in lab["learn"][:1]],
        "initial_state": lab["symptom"] + f" {entry} contains the starting point; the tests fail until you finish it.",
        "hints": [
            {"order": i + 1, "cost": (0, 10, 25, 40, 60)[i], "content": f"{('ORIENT', 'APPROACH', 'WHICH TOOL', 'NARROW DOWN', 'NEAR-SOLUTION')[i]} - {t}"}
            for i, t in enumerate(_hint_texts(lab, entry))
        ],
        "summary": lab["summary"],
        "estimated_minutes": lab["minutes"],
        "xp_reward": lab["xp"],
        "prerequisites": [f"Basic {label} SQL literacy"],
        "tags": ["fix", "hands-on", lab["tech"]] + lab["tags"],
        "linked_tutorial": TECHS[lab["tech"]][1],
        "what_you_will_learn": lab["learn"],
        "limitations": lab["limits"],
        "environment": {
            "nodes": [{"role": "primary", "os": lab.get("os") or "FixitLab SQL editor on SQLite", "hostname": "lab-primary", "ip": "127.0.0.1",
                       "specs": "local offline lab environment"}],
            "pre_installed": ["sqlite3"],
            "credentials": [{"user": "root", "password": "lab123"}],
        },
        "tasks": [{
            "id": "task_1", "title": lab["title"],
            "description": f"Finish {entry} and pass all tests in the SQL editor.",
            "background": "Graded by running your SQL on a real SQLite engine and testing the resulting data, schema and query plans.",
            "validation": {"type": "script", "script": "hidden_tests",
                           "error_message": "Hidden tests still failing - re-read the instructions and check each requirement."},
        }],
        "solution": _solution_block(lab, entry),
        "coding_mode": True,
        "coding_spec": {
            "language": "sql",
            "entrypoint": entry,
            "kind": "fix",
            **({"dialect": dialect} if dialect else {}),
            "instructions": lab["instructions"] + note + "\n",
            "files": files,
            "visible_tests": tests_v,
            "hidden_tests": tests_h,
            "timeout": 20,
        },
        "solution_explanation": "One correct solution (others pass too: the grader tests behaviour):\n\n" + (
            lab["solution"] if isinstance(lab["solution"], str)
            else "\n\n".join(f"-- {path}\n{content}" for path, content in lab["solution"].items())),
    }


def write_labs() -> int:
    n = 0
    for tech, (mod, _, _) in TECHS.items():
        labs = list(importlib.import_module(mod).LABS)
        for extra in EXTRA.get(tech, []):
            try:
                labs += [dict(x, _extra=True) for x in importlib.import_module(extra).LABS]
            except ModuleNotFoundError as exc:
                if exc.name != extra:
                    raise
        for i, lab in enumerate(labs):
            d = SCEN / tech / lab["slug"]
            d.mkdir(parents=True, exist_ok=True)
            (d / "scenario.yaml").write_text(
                yaml.safe_dump(build(lab, free=(i == 0)), sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
            (d / "check.sh").write_text(STUB, encoding="utf-8")
            (d / "check.sh").chmod(0o755)
            n += 1
    return n


RETIRE_SERVICE_CLONE = (
    "Template clone: the only task is `systemctl is-active <service>` (or pg_isready), whatever the title says, and check.sh always exits 0, so starting the service passes every one of "
    "them and the fault named in the title is never checked. Replaced by labs graded on the state of a modelled server (my-*, pg-*), on rows and plans (sq-*, dbx-*) and by the "
    "cross-engine administration labs (database-*); see docs/implementation-progress.md."
)
SERVICE_CLONE_EXTRA = {"create-postgres-database", "postgres-refused", "mysql-wont-start", "rhel-mysql-dual"}


def retire_service_clones() -> int:
    """Retire the `database` technology's service-health clones (db-* and four hand-made siblings). Content is kept."""
    n = 0
    for f in sorted(glob.glob(str(SCEN / "database" / "*" / "scenario.yaml"))):
        p = pathlib.Path(f)
        name = p.parent.name
        if not (name.startswith("db-") or name in SERVICE_CLONE_EXTRA):
            continue
        text = p.read_text(encoding="utf-8")
        data = yaml.safe_load(text) or {}
        if data.get("retired_reason") or data.get("coding_mode"):
            continue
        body = text.rstrip("\n") + "\n"
        if data.get("is_active") is not False:
            body += "is_active: false\n"
        body += "retired_reason: " + yaml.safe_dump(RETIRE_SERVICE_CLONE, width=10000).strip().removesuffix("...").strip() + "\n"
        p.write_text(body, encoding="utf-8")
        n += 1
    return n


def retire() -> dict:
    counts = {"retired_academy": 0, "reason_added_stub": 0, "retired_service_clones": retire_service_clones()}
    for tech in TECHS:
        for f in sorted(glob.glob(str(SCEN / tech / "*" / "scenario.yaml"))):
            p = pathlib.Path(f)
            text = p.read_text(encoding="utf-8")
            data = yaml.safe_load(text) or {}
            if data.get("retired_reason"):
                continue
            slug = data.get("slug", "")
            is_academy_sim = (slug.startswith("academy-") and data.get("simulation_type") == "database" and not data.get("coding_mode")
                              and tech in ("mysql", "postgresql", "database"))
            is_stub = bool(re.match(rf"^{tech}-lab-\d+$", slug)) and data.get("is_active") is False
            if not (is_academy_sim or is_stub):
                continue
            body = text.rstrip("\n") + "\n"
            if is_academy_sim and data.get("is_active") is not False:
                body += "is_active: false\n"
                counts["retired_academy"] += 1
            elif is_stub:
                counts["reason_added_stub"] += 1
            body += "retired_reason: " + yaml.safe_dump(RETIRE_ACADEMY if is_academy_sim else RETIRE_STUB, width=10000).strip().removesuffix("...").strip() + "\n"
            p.write_text(body, encoding="utf-8")
    return counts


if __name__ == "__main__":
    args = set(sys.argv[1:])
    if not args or "--labs" in args:
        print("labs written:", write_labs())
    if not args or "--retire" in args:
        print(retire())
