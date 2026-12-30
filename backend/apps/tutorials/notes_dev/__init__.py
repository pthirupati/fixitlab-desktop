"""Hand-written lesson notes for the software, delivery, data and security courses.

One ``<course_slug>.md`` file per course. ``@@ <module number> <title>`` starts a lesson and
``== <part>`` starts a part of it:

    why       what it is and why it matters (may hold a flowchart)    -> Overview
    concepts  the terms this module needs                             -> Key concepts
    example   worked example with commands and their output           -> Hands-on walkthrough
    fail      common failures: ``**1. Symptom.**`` then the fix       -> Common pitfalls & fixes
    real      how it is used at work                                  -> Key takeaways
    quiz      ``? question`` / ``+ right`` / ``- wrong`` / ``= explanation``

A course module of the catalog is nothing but these parts under the six section headings, so
section numbers (and saved read progress) do not move.
A file whose first line is ``@course`` defines a whole new course instead; it also uses
the part ``flow`` (a sequenceDiagram).
"""

from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from pathlib import Path

from apps.tutorials.quiz_bank import PASS_SCORE, build_module_quiz

_DIR = Path(__file__).resolve().parent

# part -> (section heading, sub-heading for the text)
_PLACES = {
    "why": ("Overview", ""),
    "concepts": ("Key concepts", ""),
    "example": ("Hands-on walkthrough", "Worked example"),
    "fail": ("Common pitfalls & fixes", "When it breaks"),
    "real": ("Key takeaways", "How it is used at work"),
}


# Sample output in these files was written by hand, not captured. It is labelled when a lesson is loaded,
# except for the sessions tools/check_notes_dev_examples.py runs and compares.
SAMPLE_LABEL = "Illustrative output (not captured from a live system):"
_BLOCK = re.compile(r"(?ms)^```([\w+-]*)[ \t]*\n(.*?)^```[ \t]*$")
_PROMPT = re.compile(r"^(?:\$ |> |\.\.\.|\[[^\]]+\][^>\n]*> |[\w.:=\[\]()-]+[>#] )")
_REDIS = "127.0.0.1:6379> "


def shows_output(lang: str, code: str) -> bool:
    """A session: at least one prompt line and something printed."""
    lines = code.rstrip().split("\n")
    return lang != "mermaid" and any(_PROMPT.match(x) for x in lines) and any(
        x.strip() and not _PROMPT.match(x) and not x.startswith(("#", " ", "\t")) for x in lines)


def is_run_in_ci(course: str, code: str) -> bool:
    """The same choice tools/check_notes_dev_examples.py makes."""
    lines = code.rstrip().split("\n")
    if course == "frontend-web-zero-hero":
        return "$ npx tsc --pretty false" in lines
    return (course == "redis-caching-zero-hero" and lines[0].startswith(_REDIS)
            and not any(x.startswith(("$ ", "10.0.0.", _REDIS + "INFO", _REDIS + "SLOWLOG", _REDIS + "CONFIG REWRITE"))
                        for x in lines))


def label_samples(course: str, text: str) -> str:
    def mark(block: re.Match) -> str:
        before = text[:block.start()].rstrip().rsplit("\n\n", 1)[-1].lower()
        if (not shows_output(block[1], block[2]) or is_run_in_ci(course, block[2])
                or "illustrative" in before or "not captured" in before):
            return block[0]
        return f"{SAMPLE_LABEL}\n\n{block[0]}"

    return _BLOCK.sub(mark, text)


def practice_text(symptoms) -> str:
    """The Practice & assess body: this module's own failures, to reproduce and diagnose."""
    listed = "\n".join(f"- {symptom}" for symptom in symptoms)
    return ("### Your turn\n\nBring about each of these on purpose in a lab, then work back to the cause "
            f"from the symptom alone:\n\n{listed}\n\nThen take the quiz; the pass mark is 80%.")


def _parse_quiz(text: str) -> list[dict]:
    questions = []
    for block in re.split(r"(?m)^\? ", text)[1:]:
        lines = [x.strip() for x in block.splitlines() if x.strip()]
        right = [x[2:] for x in lines if x.startswith("+ ")]
        wrong = [x[2:] for x in lines if x.startswith("- ")]
        why = " ".join(x[2:] for x in lines if x.startswith("= "))
        if len(right) != 1 or not wrong or not why:
            raise ValueError(f"bad quiz question: {lines[0]!r}")
        options = sorted([right[0], *wrong], key=lambda o: hashlib.sha256((lines[0] + o).encode()).hexdigest())
        questions.append({"question": lines[0], "options": options,
                          "answer": options.index(right[0]), "explanation": why})
    return questions


def _parse(path: Path) -> tuple[dict, dict[int, dict]]:
    text = path.read_text(encoding="utf-8")
    head: dict[str, str] = {}
    chunks = re.split(r"(?m)^@@ ", text)
    if chunks[0].startswith("@course"):
        head = dict(re.findall(r"(?m)^(\w+): *(.+)$", chunks[0]))
    lessons = {}
    for chunk in chunks[1:]:
        first, _, rest = chunk.partition("\n")
        number, _, title = first.partition(" ")
        pieces = re.split(r"(?m)^== (\w+)[ \t]*\n", rest)
        lesson = {name: body.strip() if name == "quiz" else label_samples(path.stem, body.strip())
                  for name, body in zip(pieces[1::2], pieces[2::2])}
        lesson["title"] = title.strip()
        lesson["quiz"] = _parse_quiz(lesson.get("quiz", ""))
        if int(number) in lessons:
            raise ValueError(f"{path.name}: lesson {number} appears twice")
        lessons[int(number)] = lesson
    return head, lessons


@lru_cache(maxsize=1)
def _files() -> dict[str, tuple[dict, dict[int, dict]]]:
    return {path.stem: _parse(path) for path in sorted(_DIR.glob("*.md"))}


def _quiz(topic: str, title: str, sections: list, authored: list[dict]) -> dict:
    """The written questions first, topped up to five from the lesson's own content."""
    quiz = build_module_quiz(topic, title, [row[:4] for row in sections])
    asked = {q["question"] for q in authored}
    quiz["questions"] = (authored + [q for q in quiz["questions"] if q["question"] not in asked])[:max(5, len(authored))]
    quiz["pass_score"] = PASS_SCORE
    return quiz


def apply_notes(spec: dict, sections: list) -> tuple[list, dict[int, dict]]:
    """(sections with this lesson's notes added, {section index: quiz})."""
    head, lessons = _files().get(spec.get("course_slug") or "", ({}, {}))
    lesson = None if head else lessons.get(spec.get("module_order") or 0)  # new courses are already complete
    if not lesson:
        return sections, {}
    out = [list(row) for row in sections]
    for part, (heading, sub) in _PLACES.items():
        if not lesson.get(part):
            continue
        for row in out:
            if row[0] == heading:
                title = f"### {sub}\n\n" if sub else ""
                row[1] = f"{row[1]}\n\n{title}{lesson[part]}"
                break
    symptoms = [symptom for symptom, _ in _failures(lesson.get("fail", ""))]
    for row in out:
        if row[0] == "Practice & assess" and symptoms:
            row[1] = f"{row[1]}\n\n{practice_text(symptoms)}"
    quizzes = {}
    for i, row in enumerate(out):
        if row[0] == "Practice & assess" and lesson["quiz"]:
            quizzes[i] = _quiz(spec.get("topic", ""), spec.get("title", ""), out, lesson["quiz"])
    return [tuple(row) for row in out], quizzes


def add_notes(specs: list[dict]) -> dict[str, dict[str, dict]]:
    """Add the notes to the specs in place; return {slug: {section heading: quiz}} to store."""
    quizzes: dict[str, dict[str, dict]] = {}
    for n, spec in enumerate(specs):
        if spec.get("quiz"):  # a new course: already complete, brings its own quiz
            specs[n] = {k: v for k, v in spec.items() if k != "quiz"}
            quizzes[spec["slug"]] = {"Practice & assess": spec["quiz"]}
            continue
        sections, found = apply_notes(spec, spec.get("sections") or [])
        if found or sections != spec.get("sections", []):
            specs[n] = {**spec, "sections": sections}
        if found:
            quizzes[spec["slug"]] = {sections[i][0]: quiz for i, quiz in found.items()}
    return quizzes


def _failures(text: str) -> list[tuple[str, str]]:
    return [(s.strip(" ."), f.strip()) for s, f in
            re.findall(r"(?ms)^\*\*\d+\.\s+(.+?)\*\*\s*\n\s*\n(.+?)(?=\n\s*\n|\Z)", text)]


def _course_quiz(title: str, lesson: dict, lessons: dict[int, dict]) -> dict:
    """The written questions, then this lesson's failures with other lessons' fixes as wrong answers."""
    def plain(text):
        return text.replace("`", "").replace("**", "")

    mine = _failures(lesson["fail"])
    others = [fix for other in lessons.values() for _, fix in _failures(other["fail"])
              if fix not in {f for _, f in mine}]
    questions = list(lesson["quiz"])
    for symptom, fix in mine:
        if len(questions) >= 5:
            break
        wrong = sorted(others, key=lambda o: hashlib.sha256((symptom + o).encode()).hexdigest())[:3]
        options = sorted([fix, *wrong], key=lambda o: hashlib.sha256((title + symptom + o).encode()).hexdigest())
        questions.append({"question": f"You hit this problem: {plain(symptom)}. Which action fixes it?",
                          "options": [plain(o) for o in options], "answer": options.index(fix),
                          "explanation": plain(f"{symptom}: {fix}")})
    return {"title": f"{title} — module quiz", "pass_score": PASS_SCORE, "questions": questions}


def new_course_specs(base_order: int = 2000) -> list[dict]:
    """Tutorial seed dicts for the courses that exist only as notes."""
    specs, order = [], base_order
    for slug, (head, lessons) in _files().items():
        if not head:
            continue
        total = len(lessons)
        for number, lesson in sorted(lessons.items()):
            title = lesson["title"]
            level = ("beginner", "beginner", "intermediate", "intermediate", "advanced",
                     "advanced", "expert", "expert")[min(number - 1, 7)]
            sections = [
                ("Overview", f"## Overview\n\n{lesson['why']}", "", "", ""),
                ("Key concepts", f"## Key concepts\n\n{lesson['concepts']}", "", "", ""),
                ("Hands-on walkthrough", f"## Hands-on walkthrough\n\n{lesson['example']}\n\n{lesson['flow']}", "", "", ""),
                ("Common pitfalls & fixes", f"## Common pitfalls & fixes\n\n{lesson['fail']}", "", "", ""),
                ("Practice & assess",
                 "## Practice & assess\n\nRepeat the worked example in the linked lab, break one setting on purpose, "
                 "and find it again from the symptom alone. Then take the quiz below; the pass mark is 80%.", "", "", ""),
                ("Key takeaways", f"## Key takeaways\n\n### How it is used at work\n\n{lesson['real']}\n\n"
                                  f"**Further reading:** {head['reading']}", "", "", ""),
            ]
            spec = {
                "slug": f"{slug}-m{number:02d}-{re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')[:40].strip('-')}",
                "title": f"{head['topic']}: {title}",
                "summary": f"Module {number}/{total} — {title}. {head['summary']}",
                "topic": head["topic"],
                "difficulty": "advanced" if level == "expert" else level,
                "estimated_minutes": 25,
                "playground_slug": head.get("playground", ""),
                "scenario_slug": "",
                "order": order,
                "course_slug": slug,
                "course_title": head["title"],
                "module_order": number,
                "level_track": level,
                "seo_title": f"{title} — {head['title']}",
                "seo_description": f"Module {number} of {head['title']}: {title}.",
                "seo_keywords": f"{head['topic'].lower()}, {title.lower()}",
                "sections": sections,
                "quiz": _course_quiz(f"{head['topic']}: {title}", lesson, lessons),
            }
            specs.append(spec)
            order += 1
    return specs
