"""Hand-written depth for tutorials that were thin or generic.

Each entry adds to a seeded tutorial without removing anything: a detailed explanation, a worked example, commands,
failures, real-world use and questions. Course modules keep their six sections (the text is appended inside them, so
saved read progress does not move); short guides get extra sections ahead of the assessment.
"""
from __future__ import annotations

import pkgutil
import re
from functools import lru_cache
from importlib import import_module

from ..notes_dev import practice_text
from ..quiz_bank import PASS_SCORE
from ..track_tutorials import SIMULATOR_NOTE, question, shell_block, table
from . import ai_infrastructure, dev_guides, gpu_course, gpu_operations, platform_guides
from .entry import Entry

ENTRIES: dict[str, Entry] = {**ai_infrastructure.ENTRIES, **gpu_course.ENTRIES, **gpu_operations.ENTRIES,
                             **platform_guides.ENTRIES, **dev_guides.ENTRIES}
# One file per infrastructure course (infra_<course>.py); a tutorial already written above keeps that entry.
for _module in sorted(m.name for m in pkgutil.iter_modules(__path__) if m.name.startswith("infra_")):
    for _slug, _entry in import_module(f"{__name__}.{_module}").ENTRIES.items():
        ENTRIES.setdefault(_slug, _entry)


def split_explain(text: str) -> tuple[str, str]:
    """(the introduction, the rest): cut at the first sub-heading, else after the first paragraph."""
    text = text.strip()
    cut = re.search(r"(?m)^#{3,4} ", text)
    if cut and cut.start():
        return text[:cut.start()].rstrip(), text[cut.start():]
    paragraphs = text.split("\n\n")
    take = next((i for i, p in enumerate(paragraphs) if not (p.startswith("#") and "\n" not in p)), 0) + 1
    return "\n\n".join(paragraphs[:take]), "\n\n".join(paragraphs[take:])


def _drawing(entry: Entry) -> str:
    return f"\n\n### The path, drawn\n\n```text\n{entry.diagram.strip()}\n```" if entry.diagram else ""


def _blocks(slug: str, entry: Entry) -> dict[str, str]:
    """Markdown for each part of a lesson, keyed by the part it belongs to."""
    parts = {"explain": "### How it works\n\n" + entry.explain.strip() + _drawing(entry)}
    example = ["### Worked example", "", entry.example.strip()]
    if entry.commands:
        example += ["", "#### On your own system", "", "```bash", entry.commands.strip(), "```"]
    printed = simulator_outputs(slug)
    if printed:
        example += ["", "#### Run it in the simulator", "", SIMULATOR_NOTE]
        for command, output, _ in printed:
            example += ["", shell_block(command, output)]
    parts["example"] = "\n".join(example)
    parts["failures"] = "### Troubleshooting by symptom\n\n" + table(("Symptom", "How to check", "Fix"), entry.failures)
    parts["real"] = "### In real work\n\n" + entry.real.strip()
    return parts


def _quiz(entry: Entry, title: str) -> dict:
    """The written questions, then one on each of the entry's failures until there are five."""
    questions = [question(prompt, right, wrong, why) for prompt, right, wrong, why in entry.quiz]
    failures = list(entry.failures)
    for i, (symptom, check, fix) in enumerate(failures):
        others = [f for _, _, f in failures[i + 1:] + failures[:i]]
        questions.append(question(f"{symptom}. What is the right fix?", fix, others, f"Check first: {check}."))
    return {"title": f"{title}: module quiz", "pass_score": PASS_SCORE, "questions": questions[:5]}


@lru_cache(maxsize=None)
def simulator_outputs(slug: str) -> tuple:
    """(command, output, exit code) of an entry's commands on the named lesson's simulated machine."""
    entry = ENTRIES[slug]
    if not entry.machine:
        return ()
    from ..lesson_runtime import LessonEnv
    from ..lessons import get_lesson

    env = LessonEnv(get_lesson(entry.machine))
    return tuple((command, *env.run(command)) for command in entry.run)


# Part -> the words that mark the section of a six-part course module it belongs in.
_HOMES = (("explain", ("overview",)), ("example", ("walkthrough",)), ("failures", ("pitfall",)), ("real", ("takeaway",)))


def apply(slug: str, title: str, sections: list[dict]) -> list[dict]:
    """``sections`` are dicts with heading, body, code, code_language, code_caption."""
    entry = ENTRIES.get(slug)
    if entry is None:
        return sections
    sections = [dict(s) for s in sections]
    parts = _blocks(slug, entry)
    homes = {part: next((s for s in sections if any(w in s["heading"].lower() for w in words)), None)
             for part, words in _HOMES}
    concepts = next((s for s in sections if "key concept" in s["heading"].lower()), None)
    if all(homes.values()):
        # A course module has nothing else for Key concepts: the explanation is shared between the two sections.
        if concepts is not None and concepts["body"].strip() == f"## {concepts['heading']}":
            intro, rest = split_explain(entry.explain)
            parts["explain"] = intro
            concepts["body"] = f"{concepts['body'].rstrip()}\n\n### How it works\n\n{rest}{_drawing(entry)}"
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
    if assess is not None and assess["body"].strip() == f"## {assess['heading']}":
        assess["body"] = assess["body"].rstrip() + "\n\n" + practice_text(s for s, _, _ in entry.failures)
    if assess is not None and entry.quiz:
        assess["quiz_json"] = _quiz(entry, title)
    return sections
