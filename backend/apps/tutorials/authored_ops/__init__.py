"""Fully written lessons for the operations, delivery and security courses.

One ``<name>.md`` file per course. A lesson here replaces the generated text of the
tutorial with the same slug. Standard library only: the website exporter loads this
file by path.

    @@ <tutorial slug>
    summary: one sentence
    minutes: 25
    == overview          markdown: what it is and why it matters
    == how               markdown: how it works inside
    == diagram flow | Title                (or layers | Title, map | Title | Centre)
    Name :: detail
    == walkthrough       markdown: what the examples do
    == example Title     text, one fenced block, and optionally one ```output block
    == fail Symptom      "cause: ...", "fix: ...", optionally "check: command" + ```output
    == practice          markdown: a task to do
    == real              markdown: how it is used at work
    == takeaways         markdown
    == quiz              "? question", "+ right", "- wrong", "= explanation"

A diagram belongs to the section of the part above it.

Each section is stored as prose followed by its diagrams, examples and failures as
markdown, which is what the app shows. The website gets the same things as the
``diagrams``, ``examples`` and ``failures`` keys instead of the markdown.
"""
from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from pathlib import Path

_DIR = Path(__file__).resolve().parent

HEADINGS = ("Overview", "Key concepts", "Hands-on walkthrough", "Common pitfalls & fixes",
            "Practice & assess", "Key takeaways")
# part -> index into HEADINGS
_PART_SECTION = {"overview": 0, "how": 1, "walkthrough": 2, "example": 2, "fail": 3,
                 "practice": 4, "real": 5, "takeaways": 5}
_ITEMS = {"flow": "steps", "layers": "layers", "map": "nodes"}
_FENCE = re.compile(r"(?ms)^```([\w+-]*)[ \t]*\n(.*?)^```[ \t]*$")


def _quiz(text: str) -> list[dict]:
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


def _diagram(head: str, body: str) -> dict:
    kind, title, *rest = [x.strip() for x in head.split("|")]
    items = []
    for line in body.splitlines():
        if line.strip():
            name, sep, detail = line.partition("::")
            if not sep:
                raise ValueError(f"diagram line without '::': {line!r}")
            items.append({"name": name.strip(), "detail": detail.strip()})
    if kind not in _ITEMS or len(items) < 3:
        raise ValueError(f"bad diagram: {head!r}")
    out = {"type": kind, "title": title, _ITEMS[kind]: items}
    if kind == "map":
        out["center"] = rest[0] if rest else title
    return out


def _example(title: str, body: str) -> dict:
    out = {"title": title}
    for lang, text in _FENCE.findall(body):
        if lang == "output":
            out["output"] = text.rstrip("\n")
        elif "code" in out:
            raise ValueError(f"example {title!r} has two code blocks")
        else:
            out["code"], out["lang"] = text.rstrip("\n"), lang or "text"
    prose = _FENCE.sub("", body).strip()
    if prose:
        out["text"] = prose
    if "code" not in out:
        raise ValueError(f"example {title!r} has no code block")
    return out


def _failure(symptom: str, body: str) -> dict:
    out = {"symptom": symptom}
    for lang, text in _FENCE.findall(body):
        if lang == "output":
            out["output"] = text.rstrip("\n")
    key = None
    for line in _FENCE.sub("", body).splitlines():
        m = re.match(r"(cause|fix|check):\s*(.*)$", line)
        if m:
            key = "command" if m[1] == "check" else m[1]
            out[key] = m[2].strip()
        elif key and line.strip():
            out[key] += " " + line.strip()
    if not out.get("cause") or not out.get("fix"):
        raise ValueError(f"failure {symptom!r} needs a cause and a fix")
    return out


def _fenced(lang: str, text: str) -> str:
    return f"```{lang}\n{text}\n```"


def _diagram_markdown(d: dict) -> str:
    items = d[_ITEMS[d["type"]]]
    label = lambda s: '["' + s.replace('"', "'") + '"]'
    nodes = [f"n{i}{label(x['name'])}" for i, x in enumerate(items)]
    if d["type"] == "map":
        lines = ["flowchart LR", f"  c{label(d['center'])}", *[f"  c --> {n}" for n in nodes]]
    else:
        lines = ["flowchart " + ("LR" if d["type"] == "flow" and len(items) < 5 else "TB"), "  " + " --> ".join(nodes)]
    listed = "\n".join(f"- **{x['name']}**: {x['detail']}" for x in items)
    return f"### {d['title']}\n\n{_fenced('mermaid', chr(10).join(lines))}\n\n{listed}"


def _example_markdown(x: dict) -> str:
    parts = [f"### {x['title']}", x.get("text", ""), _fenced(x["lang"], x["code"])]
    if x.get("output"):
        parts += ["Expected output:", _fenced("text", x["output"])]
    return "\n\n".join(p for p in parts if p)


def _failure_markdown(number: int, f: dict) -> str:
    parts = [f"**{number}. {f['symptom']}**", f"Cause: {f['cause']}", f"Fix: {f['fix']}"]
    if f.get("command"):
        out = f"\n{f['output']}" if f.get("output") else ""
        parts.append(_fenced("bash", f"$ {f['command']}{out}"))
    return "\n\n".join(parts)


def _lesson(chunk: str) -> tuple[str, dict]:
    slug, _, rest = chunk.partition("\n")
    pieces = re.split(r"(?m)^== (.+?)[ \t]*\n", rest)
    meta = dict(re.findall(r"(?m)^(summary|minutes): *(.+?) *$", pieces[0]))
    prose = [""] * len(HEADINGS)
    extras = [{"diagrams": [], "examples": [], "failures": []} for _ in HEADINGS]
    quiz, section = [], 0
    for head, body in zip(pieces[1::2], pieces[2::2]):
        part, _, arg = head.partition(" ")
        body = body.strip()
        if part == "quiz":
            quiz = _quiz(body)
            continue
        if part == "diagram":
            extras[section]["diagrams"].append(_diagram(arg, body))
            continue
        if part not in _PART_SECTION:
            raise ValueError(f"{slug}: unknown part {part!r}")
        section = _PART_SECTION[part]
        if part == "example":
            extras[section]["examples"].append(_example(arg, body))
        elif part == "fail":
            extras[section]["failures"].append(_failure(arg, body))
        else:
            title = {"real": "### How it is used at work\n\n", "takeaways": "### Remember\n\n",
                     "practice": "### Your turn\n\n"}.get(part, "")
            prose[section] = f"{prose[section]}\n\n{title}{body}".strip()
    sections = []
    for i, heading in enumerate(HEADINGS):
        keys = {k: v for k, v in extras[i].items() if v}
        rich = "\n\n".join(
            [_diagram_markdown(d) for d in keys.get("diagrams", [])]
            + [_example_markdown(x) for x in keys.get("examples", [])]
            + [_failure_markdown(n, f) for n, f in enumerate(keys.get("failures", []), 1)])
        base = f"## {heading}\n\n{prose[i]}".rstrip()
        sections.append({"heading": heading, "body": f"{base}\n\n{rich}" if rich else base,
                         "rich": rich, "keys": keys})
    return slug.strip(), {"summary": meta.get("summary", ""), "minutes": int(meta.get("minutes", 0)),
                          "sections": sections, "quiz": quiz}


@lru_cache(maxsize=1)
def lessons() -> dict[str, dict]:
    """{tutorial slug: lesson}."""
    found: dict[str, dict] = {}
    for path in sorted(_DIR.glob("*.md")):
        for chunk in re.split(r"(?m)^@@ ", path.read_text(encoding="utf-8"))[1:]:
            try:
                slug, lesson = _lesson(chunk)
            except ValueError as exc:
                raise ValueError(f"{path.name}: {chunk.splitlines()[0]}: {exc}") from exc
            if slug in found:
                raise ValueError(f"{path.name}: {slug} appears twice")
            found[slug] = lesson
    return found


@lru_cache(maxsize=1)
def _bodies() -> frozenset[str]:
    return frozenset(s["body"] for lesson in lessons().values() for s in lesson["sections"])


def is_authored(body: str) -> bool:
    """True for a section body from these files: the app must not pad it."""
    return body in _bodies()
