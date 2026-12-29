"""Full lesson text for the programming, web and database courses.

One ``<course_slug>.md`` file per course; see FORMAT.md beside this file. A lesson
written here replaces the generated text of all six sections (headings and section
numbers stay, so saved read progress still points at the same place).

Each section has two forms: ``body`` is self-contained Markdown for the app, and
``web`` splits diagrams, examples and failures into the fields the website draws.

Standard library only: tools/build_site_data.py and the example checker load this
file without Django.
"""
from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from pathlib import Path

_DIR = Path(__file__).resolve().parent
PARTS = ("why", "inside", "diagram", "examples", "fail", "practice", "real", "quiz")
HEADINGS = ("Overview", "Key concepts", "Hands-on walkthrough", "Common pitfalls & fixes",
            "Practice & assess", "Key takeaways")
FENCE = re.compile(r"(?ms)^```([\w+-]*)[^\n]*\n(.*?)^```[ \t]*\n?")


def parse_examples(text: str) -> list[dict]:
    """``### title``, prose, one code block and, if it was run, one ``output`` block."""
    examples = []
    for chunk in re.split(r"(?m)^### ", text)[1:]:
        title, _, rest = chunk.partition("\n")
        blocks = list(FENCE.finditer(rest))
        code = next((b for b in blocks if b.group(1) != "output"), None)
        if not code:
            raise ValueError(f"example without code: {title!r}")
        out = next((b for b in blocks if b.group(1) == "output" and b.start() >= code.end()), None)
        prose = (rest[:code.start()] + rest[(out or code).end():]).strip()
        example = {"title": title.strip(), "text": prose, "code": code.group(2).rstrip("\n"), "lang": code.group(1)}
        if out:
            example["output"] = out.group(2).rstrip("\n")
        examples.append(example)
    return examples


def _example_markdown(x: dict) -> str:
    parts = [f"### {x['title']}", x["text"], f"```{x['lang']}\n{x['code']}\n```"]
    if "output" in x:
        parts.append(f"Output:\n\n```text\n{x['output']}\n```")
    return "\n\n".join(p for p in parts if p)


def parse_diagram(text: str) -> dict:
    head = dict(re.findall(r"(?m)^(type|title|center): *(.+?) *$", text))
    steps = [{"name": n.strip(), "detail": d.strip()} for n, d in re.findall(r"(?m)^- ([^:\n]+): (.+)$", text)]
    if head.get("type") not in ("flow", "layers", "map") or len(steps) < 3 or not head.get("title"):
        raise ValueError(f"bad diagram: {text[:60]!r}")
    key = {"flow": "steps", "layers": "layers", "map": "nodes"}[head["type"]]
    return {"type": head["type"], "title": head["title"],
            **({"center": head.get("center", head["title"])} if head["type"] == "map" else {}), key: steps}


def _diagram_markdown(d: dict) -> str:
    """The same picture as a Mermaid flowchart, with the details listed under it."""
    steps = d.get("steps") or d.get("layers") or d.get("nodes")
    label = lambda s: '["' + s.replace('"', "'") + '"]'
    lines = ["flowchart TB" if d["type"] != "map" else "flowchart LR"]
    if d["type"] == "map":
        lines.append(f"  hub{label(d['center'])}")
        lines += [f"  hub --> n{i}{label(s['name'])}" for i, s in enumerate(steps)]
    else:
        link = " --> " if d["type"] == "flow" else " --- "
        lines += [f"  n{i}{label(s['name'])}" for i, s in enumerate(steps)]
        lines.append("  " + link.join(f"n{i}" for i in range(len(steps))))
    mermaid = "\n".join(lines)
    listed = "\n".join(f"- {s['name']}: {s['detail']}" for s in steps)
    return f"### {d['title']}\n\n```mermaid\n{mermaid}\n```\n\n{listed}"


def parse_failures(text: str) -> list[dict]:
    failures = []
    for chunk in re.split(r"(?m)^\*\*\d+\.\s+", text)[1:]:
        symptom, _, rest = chunk.partition("**")
        fields = re.split(r"(?m)^(Cause|Fix):[ \t]*", rest)
        found = {k.lower(): v.strip() for k, v in zip(fields[1::2], fields[2::2])}
        if not found.get("cause") or not found.get("fix"):
            raise ValueError(f"failure needs Cause: and Fix: — {symptom!r}")
        failures.append({"symptom": symptom.strip(), **found})
    return failures


def parse_quiz(text: str) -> list[dict]:
    questions = []
    for block in re.split(r"(?m)^\? ", text)[1:]:
        lines = [x.strip() for x in block.splitlines() if x.strip()]
        right = [x[2:] for x in lines if x.startswith("+ ")]
        wrong = [x[2:] for x in lines if x.startswith("- ")]
        why = " ".join(x[2:] for x in lines if x.startswith("= "))
        if len(right) != 1 or len(wrong) < 2 or not why:
            raise ValueError(f"bad quiz question: {lines[0]!r}")
        options = sorted([right[0], *wrong], key=lambda o: hashlib.sha256((lines[0] + o).encode()).hexdigest())
        questions.append({"question": lines[0], "options": options,
                          "answer": options.index(right[0]), "explanation": why})
    return questions


def _join(*parts: str) -> str:
    return "\n\n".join(p.strip() for p in parts if p and p.strip())


def build_lesson(title: str, parts: dict[str, str], reading: str) -> dict:
    missing = [p for p in PARTS if not parts.get(p)]
    if missing:
        raise ValueError(f"{title!r} lacks {', '.join(missing)}")
    diagram = parse_diagram(parts["diagram"])
    examples = parse_examples(parts["examples"])
    failures = parse_failures(parts["fail"])
    quiz = parse_quiz(parts["quiz"])
    if not examples or not failures or len(quiz) < 5:
        raise ValueError(f"{title!r}: needs examples, failures and five questions")
    failure_md = "\n\n".join(f"**{i}. {f['symptom']}**\n\nCause: {f['cause']}\n\nFix: {f['fix']}"
                             for i, f in enumerate(failures, 1))
    plain = {
        "Overview": _join("## Overview", parts["why"]),
        "Key concepts": _join("## Key concepts", parts["inside"]),
        "Hands-on walkthrough": "## Hands-on walkthrough",
        "Common pitfalls & fixes": "## Common pitfalls & fixes",
        "Practice & assess": _join("## Practice & assess", parts["practice"]),
        "Key takeaways": _join("## Key takeaways", parts["real"], f"**Further reading:** {reading}"),
    }
    extra = {
        "Key concepts": {"diagrams": [diagram]},
        "Hands-on walkthrough": {"examples": examples},
        "Common pitfalls & fixes": {"failures": failures},
    }
    markdown = {
        "Key concepts": _diagram_markdown(diagram),
        "Hands-on walkthrough": "\n\n".join(_example_markdown(x) for x in examples),
        "Common pitfalls & fixes": failure_md,
    }
    sections = {h: {"body": _join(plain[h], markdown.get(h, "")), "web": {"body": plain[h], **extra.get(h, {})}}
                for h in HEADINGS}
    return {"title": title, "sections": sections, "quiz": quiz, "examples": examples}


def parse_file(path: Path) -> dict[int, dict]:
    lessons: dict[int, dict] = {}
    head, *chunks = re.split(r"(?m)^@@ ", path.read_text(encoding="utf-8"))
    reading = re.search(r"(?m)^reading: *(.+)$", head)
    if not reading:
        raise ValueError(f"{path.name}: needs a reading: line")
    for chunk in chunks:
        first, _, rest = chunk.partition("\n")
        number, _, title = first.partition(" ")
        pieces = re.split(r"(?m)^== (\w+)[ \t]*\n", rest)
        if int(number) in lessons:
            raise ValueError(f"{path.name}: lesson {number} appears twice")
        try:
            lessons[int(number)] = build_lesson(title.strip(), dict(zip(pieces[1::2], pieces[2::2])), reading.group(1))
        except ValueError as exc:
            raise ValueError(f"{path.name} lesson {number}: {exc}") from exc
    return lessons


def files() -> list[Path]:
    return sorted(p for p in _DIR.glob("*.md") if p.name != "FORMAT.md")


@lru_cache(maxsize=1)
def lessons() -> dict[tuple[str, int], dict]:
    return {(path.stem, number): lesson for path in files() for number, lesson in parse_file(path).items()}


def lesson_for(course_slug: str, module_order: int) -> dict | None:
    return lessons().get((course_slug or "", module_order or 0))


def apply_written(specs: list[dict]) -> dict[str, dict[str, dict]]:
    """Put the written text into the specs; return {slug: {section heading: quiz}} to store."""
    quizzes: dict[str, dict[str, dict]] = {}
    for n, spec in enumerate(specs):
        lesson = lesson_for(spec.get("course_slug"), spec.get("module_order"))
        if not lesson:
            continue
        specs[n] = {**spec, "sections": [(h, lesson["sections"][h]["body"], "", "", "") for h in HEADINGS]}
        quizzes[spec["slug"]] = {"Practice & assess": {
            "title": f"{spec['title']} — module quiz", "pass_score": 0.8, "questions": lesson["quiz"]}}
    return quizzes
