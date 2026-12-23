#!/usr/bin/env python3
"""Write the AI/ML + prompt-engineering coding labs to scenarios/ and retire the template clones they replace.

  python3 scripts/aiml_lab_author.py            # write labs + retire clones
  python3 scripts/aiml_lab_author.py --dry-run

Labs: scripts/aiml_labs_ml.py (`ml-*`, technology ai-ml) and scripts/aiml_labs_pe.py (`pe-*`, technology prompt-engineering).
Proof that each starter fails, each reference passes and each partial fix fails: backend/tests/test_aiml_labs.py.
Idempotent: re-running rewrites the same files.
"""
from __future__ import annotations

import argparse
import ast
import stat
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import aiml_lab_authoring as A  # noqa: E402
import aiml_labs_ml  # noqa: E402
import aiml_labs_pe  # noqa: E402

ROOT = HERE.parent
SCEN = ROOT / "scenarios"
LABS = {**aiml_labs_ml.LABS, **aiml_labs_pe.LABS}

TUTORIAL = {"ai-ml": "ai-infrastructure-zero-hero", "prompt-engineering": "prompt-engineering-zero-hero"}
PRIORITY = {"easy": "Low", "medium": "Medium", "hard": "High"}

RETIRED_ML = ("Template clone: its grader ran `systemctl is-active nginx` (99 of 100 academy-ai-ml labs), which has nothing to do "
              "with ML, so 100 titles taught one skill; replaced by the ml-* labs that run the learner's code against deterministic "
              "datasets and stub models, see docs/implementation-progress.md")
RETIRED_PE = ("Template clone: 100 academy-prompt-engineering labs share 10 lexical rule-sets (a role word, a length word, a minimum "
              "word count) that a keyword list satisfies without a working prompt; one representative per template stays, the rest "
              "are replaced by pe-* labs that run the prompt against a deterministic stub model and grade the output, see "
              "docs/implementation-progress.md")


def description(spec: dict) -> str:
    limits = " ".join(spec["limits"])
    return (
        f"CONTEXT: {spec['title']}. A team that ships ML and LLM features has raised a ticket and the engineer on call (you) "
        "fixes it in the Python editor.\n\n"
        "ENVIRONMENT: FixitLab Python editor, standard library only, no network and no paid API. Everything the lab needs "
        "(a deterministic dataset generator, a stub model, a stub LLM) is written out in solution.py under the LAB WORLD marker "
        "so you can read it; Check Solution grades your code against its own pristine copy, so editing that part changes nothing.\n\n"
        f"SYMPTOM / STARTING STATE: {spec['symptom']}\n\n"
        "OBJECTIVE: " + " ".join(spec["instructions"].split("\n")[0].split()) + "\n\n"
        "WORK TO DO: read the instructions in the editor, press Run to see the current behaviour, change the code or prompt in "
        "the part above the LAB WORLD marker, and press Run again. Work from the output, one change at a time.\n\n"
        "VERIFY: Check Solution runs every visible and hidden test against what your code or prompt actually produces. Any "
        "correct solution passes; the grader checks outputs, not wording.\n\n"
        f"LIMITATIONS: {limits}\n"
    )


def hints(spec: dict) -> list[dict]:
    labels = ("ORIENT", "APPROACH", "WHICH TOOL", "NARROW DOWN", "NEAR-SOLUTION")
    return [{"order": i + 1, "cost": cost, "content": f"{labels[i]} — {text}"} for i, (cost, text) in enumerate(spec["hints"])]


def solution_summary(spec: dict) -> str:
    """What the fix is, naming the learner functions it lives in (the quality gate wants a lab-specific solution)."""
    tree = ast.parse(A.compose_file(spec, "ref").split(A.WORLD_MARK)[0])
    nodes = [n for top in tree.body for n in (top.body if isinstance(top, ast.ClassDef) else [top])]
    names = [n.name for n in nodes if isinstance(n, ast.FunctionDef) and not n.name.startswith("__")]
    return f"{spec['explanation']} Fix is in: {', '.join(dict.fromkeys(names))}."


def scenario(spec: dict) -> dict:
    vis, hid = A.build_tests(spec)
    tech = spec["tech"]
    kind = "fix" if spec["category"] in ("Fix", "Harden") else "impl"
    return {
        "title": spec["title"],
        "slug": spec["slug"],
        "technology": tech,
        "category": spec["category"],
        "difficulty": spec["difficulty"],
        "scenario_type": "fix" if kind == "fix" else "build",
        "lab_mode": "simulation",
        "simulation_type": "python",
        "coding_mode": True,
        "time_limit": int(spec["minutes"]) * 60 + 600,
        "max_score": 100,
        "is_free": spec["difficulty"] == "easy",
        "jira_priority": PRIORITY[spec["difficulty"]],
        "description": description(spec),
        "objectives": [
            "Reproduce the problem: press Run and read what the code or the prompt produces",
            "Change the part of solution.py above the LAB WORLD marker until the output is right",
            "Pass Check Solution: hidden tests cover cases you have not seen",
        ],
        "initial_state": spec["symptom"] + " solution.py is runnable; the tests fail until you fix it.",
        "hints": hints(spec),
        "coding_spec": {
            "language": "python",
            "entrypoint": "solution.py",
            "kind": kind,
            "instructions": spec["instructions"].rstrip() + "\nClick Run to try it, then Check Solution to grade.\n",
            "files": [{"path": "solution.py", "content": A.compose_file(spec, "starter"), "readonly": False}],
            "visible_tests": vis,
            "hidden_tests": hid,
            "timeout": 12,
        },
        "summary": spec["summary"],
        "estimated_minutes": int(spec["minutes"]),
        "xp_reward": int(spec["xp"]),
        "prerequisites": ["Basic Python"],
        "tags": [tech, "hands-on", "graded-by-execution"],
        "linked_tutorial": TUTORIAL[tech],
        "what_you_will_learn": spec["learn"],
        "environment": {
            "nodes": [{"role": "primary", "os": "FixitLab Python editor", "hostname": "lab-primary", "ip": "127.0.0.1",
                       "specs": "local offline lab environment"}],
            "pre_installed": ["python3"],
            "credentials": [{"user": "root", "password": "lab123"}],
        },
        "tasks": [{
            "id": "task_1",
            "title": spec["title"],
            "description": "Fix solution.py and pass every test in the Python editor.",
            "background": "This lab is graded by running your code or prompt against test cases and judging the output, not by matching commands or wording.",
            "validation": {"type": "custom_script", "script": "hidden_tests",
                           "error_message": "Hidden tests still failing: re-read the instructions and check the cases you have not run."},
        }],
        "solution_explanation": spec["explanation"] + "\n\nOne correct solution (others pass too; the grader tests behaviour):\n\n"
                                + A.compose_file(spec, "ref").split(A.WORLD_MARK)[0].rstrip() + "\n",
        "solution": {"summary": solution_summary(spec),
                     "files_changed": ["solution.py"], "commands_run": [], "reference_docs": TUTORIAL[tech]},
    }


def write_lab(spec: dict, dry_run: bool) -> Path:
    d = SCEN / spec["tech"] / spec["slug"]
    if not dry_run:
        d.mkdir(parents=True, exist_ok=True)
        (d / "scenario.yaml").write_text(
            yaml.dump(scenario(spec), default_flow_style=False, sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
        check = d / "check.sh"
        check.write_text("#!/usr/bin/env bash\n# coding_mode lab: graded by hidden_tests via /code-validate/\nexit 0\n", encoding="utf-8")
        check.chmod(check.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return d


def retire(tech: str, keep: set[str], reason: str, dry_run: bool) -> int:
    n = 0
    for f in sorted((SCEN / tech).glob("academy-*/scenario.yaml")):
        slug = f.parent.name
        text = f.read_text(encoding="utf-8")
        data = yaml.safe_load(text) or {}
        if slug in keep or data.get("is_active") is False:
            continue
        if not dry_run:
            if not text.endswith("\n"):
                text += "\n"
            f.write_text(text + "is_active: false\nretired_reason: " + yaml.dump(reason, width=10_000).strip().removesuffix("...").strip()
                         + "\n", encoding="utf-8")
        n += 1
    return n


def representative_per_title(tech: str) -> set[str]:
    keep, seen = set(), set()
    for f in sorted((SCEN / tech).glob("academy-*/scenario.yaml")):
        data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        title = str(data.get("title"))
        if title not in seen and data.get("is_active") is not False:
            seen.add(title)
            keep.add(f.parent.name)
    return keep


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    for spec in LABS.values():
        A.check_spec(spec)
        print("lab ", write_lab(spec, args.dry_run).relative_to(ROOT))
    # ai-ml: keep academy-ai-ml-001 (a hand-written lab graded on real service state, see test_ai_onramp_learn_labs.py)
    print("retired academy-ai-ml-*:", retire("ai-ml", {"academy-ai-ml-001-learn-dataset"}, RETIRED_ML, args.dry_run))
    # prompt-engineering: one representative per distinct template stays active
    print("retired academy-prompt-engineering-*:",
          retire("prompt-engineering", representative_per_title("prompt-engineering"), RETIRED_PE, args.dry_run))


if __name__ == "__main__":
    main()
