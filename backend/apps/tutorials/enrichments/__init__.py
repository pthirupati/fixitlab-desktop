"""Hand-written depth for tutorials that were thin or generic.

Each entry adds to a seeded tutorial without removing anything: a detailed explanation, a worked example, commands,
failures, real-world use and questions. Course modules keep their six sections (the text is appended inside them, so
saved read progress does not move); short guides get extra sections ahead of the assessment.
"""
from __future__ import annotations

from ..quiz_bank import PASS_SCORE, build_module_quiz
from ..track_tutorials import SIMULATOR_NOTE, shell_block, table
from . import ai_infrastructure, gpu_course, gpu_operations, platform_guides
from .entry import Entry

ENTRIES: dict[str, Entry] = {**ai_infrastructure.ENTRIES, **gpu_course.ENTRIES, **gpu_operations.ENTRIES,
                             **platform_guides.ENTRIES}


def simulator_outputs(entry: Entry) -> list[tuple[str, str, int]]:
    """(command, output, exit code) of the entry's commands on the named lesson's simulated machine."""
    if not entry.machine:
        return []
    from ..lesson_runtime import LessonEnv
    from ..lessons import get_lesson

    env = LessonEnv(get_lesson(entry.machine))
    return [(command, *env.run(command)) for command in entry.run]


def _blocks(entry: Entry) -> dict[str, str]:
    """Markdown for each part of a lesson, keyed by the part it belongs to."""
    parts = {"explain": "### How it works\n\n" + entry.explain.strip()}
    if entry.diagram:
        parts["explain"] += f"\n\n### The path, drawn\n\n```text\n{entry.diagram.strip()}\n```"
    example = ["### Worked example", "", entry.example.strip()]
    if entry.commands:
        example += ["", "#### On your own system", "", "```bash", entry.commands.strip(), "```"]
    printed = simulator_outputs(entry)
    if printed:
        example += ["", "#### Run it in the simulator", "", SIMULATOR_NOTE]
        for command, output, _ in printed:
            example += ["", shell_block(command, output)]
    parts["example"] = "\n".join(example)
    parts["failures"] = "### Troubleshooting by symptom\n\n" + table(("Symptom", "How to check", "Fix"), entry.failures)
    parts["real"] = "### In real work\n\n" + entry.real.strip()
    return parts


def _quiz(entry: Entry, topic: str, title: str, rows: list) -> dict:
    """The written questions first, topped up to five from the lesson's own text."""
    own = []
    for question, right, wrong, why in entry.quiz:
        options = list(wrong)
        answer = sum(map(ord, question)) % (len(options) + 1)
        options.insert(answer, right)
        own.append({"question": question, "options": options, "answer": answer, "explanation": why})
    more = build_module_quiz(topic, title, [tuple(r[:4]) for r in rows], count=5)["questions"]
    asked = {q["question"] for q in own}
    questions = (own + [q for q in more if q["question"] not in asked])[:5]
    return {"title": f"{title}: module quiz", "pass_score": PASS_SCORE, "questions": questions}


# Part -> the words that mark the section of a six-part course module it belongs in.
_HOMES = (("explain", ("overview",)), ("example", ("walkthrough",)), ("failures", ("pitfall",)), ("real", ("takeaway",)))


def apply(slug: str, topic: str, title: str, sections: list[dict]) -> list[dict]:
    """``sections`` are dicts with heading, body, code, code_language, code_caption."""
    entry = ENTRIES.get(slug)
    if entry is None:
        return sections
    sections = [dict(s) for s in sections]
    parts = _blocks(entry)
    homes = {part: next((s for s in sections if any(w in s["heading"].lower() for w in words)), None)
             for part, words in _HOMES}
    if all(homes.values()):
        for part, home in homes.items():
            home["body"] = home["body"].rstrip() + "\n\n" + parts[part]
    else:
        extra = [("How it works", "explain"), ("Worked example", "example"), ("Troubleshooting", "failures"),
                 ("In production", "real")]
        added = [{"heading": heading, "body": parts[part], "code": "", "code_language": "bash", "code_caption": ""}
                 for heading, part in extra]
        last = sections[-1:] if sections and "assess" in sections[-1]["heading"].lower() else []
        sections = sections[: len(sections) - len(last)] + added + last
    assess = next((s for s in sections if "assess" in s["heading"].lower() or "quiz" in s["heading"].lower()), None)
    if assess is not None and entry.quiz:
        rows = [(s["heading"], s["body"], s["code"], s["code_language"]) for s in sections]
        assess["quiz_json"] = _quiz(entry, topic, title, rows)
    return sections
