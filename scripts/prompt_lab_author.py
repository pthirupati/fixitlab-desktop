#!/usr/bin/env python3
"""Write the 90 task-graded prompt labs from scripts/prompt_specs.py into their scenario.yaml files.

    backend/.venv/bin/python scripts/prompt_lab_author.py [--check]

Proof that each untouched lab fails, each reference passes, and keyword stuffing and other labs' references fail:
backend/tests/test_prompt_task_labs.py. ``--check`` writes nothing and fails if a file is out of date.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import author_lab_content as content  # noqa: E402
import prompt_specs  # noqa: E402
from lab_environment import ticket_sections  # noqa: E402
from author_practice_content import DUMPER, LOADER, SCENARIOS, hint_list  # noqa: E402

FOLDER = SCENARIOS / "prompt-engineering"
# the old probe (systemctl is-active model-server) had nothing to do with the task and nothing runs it for prompt labs
CHECK_SH = "#!/usr/bin/env bash\n# coding_mode lab: graded by the prompt playground via /prompt-validate/\nexit 0\n"
LESSONS = {
    "Instruction Design": "A reliable instruction names a role, the input, the reader, the answer layout, the limit, what is "
                          "ruled out and what to do when a fact is absent.",
    "Context Management": "More context is not better. Keep the documents that answer the question, drop stale and unrelated "
                          "ones, fence them, and ask after them.",
    "Few-Shot Examples": "Examples teach the labels and the reply shape. Label them correctly, balance them and keep your test "
                         "cases out.",
    "Prompt Evaluation": "Test a prompt where it is likely to break: on the thresholds, just below them, and in every class.",
    "Tool Use": "A model picks and fills a tool from its definition: a clear description, typed parameters, enums, required "
                "fields, and a rule for when not to call it.",
    "Structured Output": "State the keys and types, show one correct object, say how to write a missing value, and ask for the "
                         "JSON alone.",
    "Safety Guardrails": "Write one rule per sentence: what is allowed, what needs a yes, what is refused. Treat user text as "
                         "data inside tags.",
    "Agents": "An agent needs an ordered plan that looks before it changes, an approval gate, a step cap, a stop test and a "
              "person to hand over to.",
    "Prompt Debugging": "Change the line that causes the symptom, keep what already works, and add only the rule that is "
                        "missing.",
    "Jinja2 Templates": "A template keeps the fixed wording once and fills in variables, loops and conditions for each request.",
}


def anchor(task: dict) -> str:
    """What is particular to this task's materials, for the first hint."""
    kind = task["type"]
    if kind == "fewshot":
        return f"the labels {', '.join(task['labels'])}"
    if kind == "evalset":
        return f"the thresholds on {task['var']}"
    if kind == "guardrail":
        return f"the {{{task['var']}}} text and the rule about {' '.join(task['confirm'])}"
    if kind == "agent":
        return f"the changing tool {task['write']}"
    if kind == "template":
        return f"the two data sets with {', '.join(task['cases'][0]['data'])}"
    return "the materials"


def apply(data: dict, lab: dict) -> dict:
    """The lab's scenario, with every learner-facing field written from the spec."""
    title, ex = lab["title"], lab["exercise"]
    objective = f"Write the prompt for this task: {lab['subject']}."
    if lab["topic"] == "Jinja2 Templates":
        objective = f"Write the Jinja2 template for this task: {lab['subject']}."
    elif lab["topic"] == "Prompt Debugging":
        objective = f"Repair the prompt behind this problem: {lab['subject']}."
    instructions = f"{objective} The exercise panel has the materials and every requirement. Press Complete Lesson to grade."
    objectives = [lab["learn"], "Meet every requirement listed in the exercise", "Pass the server check with Complete Lesson"]
    data.pop("is_active", None)
    data.pop("retired_reason", None)
    data.update(
        title=title,
        description=(f"CONTEXT: Ticket: {title}.\n\nOBJECTIVE: {instructions}\n\n"
                     f"TASK MATERIALS:\n{lab['goal']}\n\n"
                     "VERIFY: Complete Lesson checks your text on the server against this task's own materials. The checks are "
                     "fixed rules, not a language model: passing shows the prompt has what the task needs."),
        objectives=objectives,
        what_you_will_learn=list(objectives),
        initial_state=(f"The prompt playground opens on the {lab['subject']} exercise. "
                       + ("The editor holds the prompt that misbehaves." if lab.get("starter") else "The editor is empty.")),
        summary=f"{lab['learn']}.",
        hints=hint_list([f"Goal: {lab['learn']}. In the exercise panel, study {anchor(lab['task'])}.", *lab["hints"],
                         f"{content.GENERATED} ({ex}):\n{lab['reference']}"]),
        coding_mode=True,
        coding_spec={
            "kind": "prompt",
            "language": "text",
            "prompt_config": {
                "persona": "A rule-based practice assistant for prompt engineering.",
                "lesson": [{"heading": lab["topic"], "body": LESSONS[lab["topic"]]}],
                "rubric": ["task", "context", "constraints", "format"],
                "exercises": [{
                    "id": ex,
                    "title": lab["subject"][:1].upper() + lab["subject"][1:],
                    "goal": lab["goal"],
                    "starter": lab.get("starter", ""),
                    "success": {"task": lab["task"]},
                    "success_response": "Every requirement of this task is met.",
                    "partial_response": "Compare your text with each requirement and the materials, then test again.",
                }],
            },
            "instructions": instructions,
            "hidden_tests": [{"name": "smoke_hidden", "code": "assert True"}],
        },
        tasks=[{
            "id": "task_1",
            "title": title,
            "description": instructions,
            "validation": {"type": "custom_script", "script": "hidden_tests",
                           "error_message": "A requirement is not met yet. The checklist names it."},
        }],
        solution_explanation="",
    )
    content.statement(data)
    content.prompt_lab(data, {ex: lab["reference"]})
    data["description"] = ticket_sections(data)
    return data


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    changed = 0
    for slug, lab in prompt_specs.LABS.items():
        path = FOLDER / slug / "scenario.yaml"
        text = path.read_text(encoding="utf-8")
        data = apply(yaml.load(text, Loader=LOADER), lab)
        new = yaml.dump(data, Dumper=DUMPER, sort_keys=False, allow_unicode=True, width=100)
        if yaml.load(new, Loader=LOADER) != yaml.load(text, Loader=LOADER):
            changed += 1
            if not args.check:
                path.write_text(new, encoding="utf-8")
        check = path.with_name("check.sh")
        if check.read_text(encoding="utf-8") != CHECK_SH:
            changed += 1
            if not args.check:
                check.write_text(CHECK_SH, encoding="utf-8")
    print(f"prompt task labs: {len(prompt_specs.LABS)}, {'files out of date' if args.check else 'files written'}: {changed}")
    return 1 if args.check and changed else 0


if __name__ == "__main__":
    sys.exit(main())
