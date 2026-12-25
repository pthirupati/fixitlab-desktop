"""Deterministic end-of-module quiz built from the lesson's own content.

Five questions per lesson, each taken from something the lesson actually says:
troubleshooting symptoms and fixes, commands (quick-reference tables, walkthrough
steps, commented code), concept definitions and section points. Wrong options are
other items of the same kind from the same lesson, so they are plausible and
clearly wrong only to someone who read it. No randomness or clock: the same
lesson always renders the same quiz.

A command question has three options where the lesson holds only two other
commands. Standard library only: tools/build_site_data.py loads this file by path.
"""

from __future__ import annotations

import hashlib
import re

PASS_SCORE = 0.8
_OPTIONS = 4
_MAX_TEXT = 260

# Appended to every seeded section; it is the same boilerplate everywhere.
_APPENDIX = "## Architecture, commands & reference"
_SHELL_LANGS = {"", "bash", "sh", "shell", "console", "text"}
# Headings that are navigation or wrap-up, not material to ask about.
_SKIP_HEADINGS = (
    "assess", "quiz", "checkpoint", "where to go", "takeaway", "overview", "try ", "practise",
    "practice", "playground", "putting it together", "put it together", "key concepts",
    "walkthrough", "pitfall", "run it", "explore a live",
)
# A code comment that refers to another line cannot be asked on its own.
_RELATIVE_COMMENT = re.compile(
    r"^(or\b|same\b|also\b|again\b|now\b|then\b|and\b|but\b|alternative|likewise|equivalently|cleaner|"
    r"this\b|these\b|that\b|it\b|wrong|bad\b|good\b|correct\b|don't|do not|never\b|example\b|e\.g|debian|ubuntu|rhel\b)|same thing|as above",
    re.I,
)
_VAGUE_OPENER = re.compile(r"^(this|that|these|those|it|its|they|then|so|and|but|or|here|there|such|"
                           r"once|now|also|for example|in other words|the same|notice|you can see)\b", re.I)

# Used only when a lesson holds too little to fill the quiz (an empty or stub lesson).
_FALLBACK: tuple[tuple[str, str, tuple[str, str, str], str], ...] = (
    ("{module}: something is misbehaving. What do you do first?",
     "Record the symptom, recent changes and current logs before changing anything",
     ("Restart the affected service, then read the logs if it fails again",
      "Roll back the most recent deployment, then work out whether it was related",
      "Apply the fix that worked for the last similar incident and watch the metrics"),
     "Evidence collected before a change can tell you whether the change helped."),
    ("Which change procedure is safest for {module}?",
     "Try it outside production, apply it in small steps and have a rollback ready",
     ("Apply it to every host in one maintenance window so they stay identical",
      "Apply it to production off-peak and write the rollback only if it fails",
      "Test it once on the busiest production host before doing the rest"),
     "Small, reversible steps limit how much a wrong assumption can break."),
    ("How do you confirm a {module} fix worked?",
     "Reproduce the original check and see that it now passes",
     ("Confirm the service process is running again",
      "Confirm the command that applied the fix exited without error",
      "Wait for the alert to stop firing on its own"),
     "Only the check that showed the problem can show that it is gone."),
    ("How should access for {topic} automation be granted?",
     "Its own identity with only the permissions the task needs",
     ("The team's shared administrator account, with the password rotated yearly",
      "The personal token of whoever wrote the automation",
      "A service identity with administrator rights so it never fails on permissions"),
     "Least privilege limits what a leaked credential can do and keeps the audit trail meaningful."),
    ("What should you record after resolving a {module} incident?",
     "Symptom, root cause, the fix and how to prevent a repeat",
     ("The name of the person whose change caused it",
      "Only the commands typed, in the order they were run",
      "The time it was closed and the ticket number"),
     "The next responder needs the cause and the check, not the blame."),
)


def _h(*parts: str) -> int:
    return int(hashlib.sha256("::".join(parts).encode("utf-8")).hexdigest()[:12], 16)


def _clean(text: str) -> str:
    """Plain text: the app and the website show quiz strings as they are."""
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text or "")
    text = text.replace("**", "").replace("`", "")
    text = re.sub(r"(?<![\w*])\*(\w[^*\n]*?\w)\*(?![\w*])", r"\1", text)
    return " ".join(text.split())


def _short(text: str, limit: int = _MAX_TEXT) -> str:
    """Whole sentences up to ``limit`` characters."""
    text = _clean(text)
    if len(text) <= limit:
        return text
    out = ""
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if len(out) + len(sentence) > limit:
            break
        out += sentence + " "
    return out.strip() or text[:limit].rsplit(" ", 1)[0] + "…"


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{3,}", text.lower()) if w not in {"the", "and", "for", "with", "from"}}


def _overlap(a: str, b: str) -> float:
    x, y = _words(a), _words(b)
    return len(x & y) / min(len(x), len(y)) if x and y else 0.0


def _body(body: str) -> str:
    return (body or "").split(_APPENDIX)[0]


def _command_ok(cmd: str) -> bool:
    return (
        3 <= len(cmd) <= 100
        and bool(re.match(r"(\$ )?[A-Za-z./~]", cmd))
        and not cmd.endswith(("\\", "{", "(", ":", ","))
        and not re.match(r"(import|from|def|class|apiVersion|kind|return|const|let|function)\b", cmd)
        and not re.match(r"[A-Za-z_][\w.]*\s*=\s", cmd)
        and "-->" not in cmd
    )


# ── Facts: each is (kind, prompt-subject, answer, explanation) ─────────────────

def _pitfalls(body: str) -> list[tuple[str, str]]:
    out = []
    for m in re.finditer(r"(?ms)^\*\*\d+\.\s+(.+?)\*\*\s*\n\s*\n(.+?)(?=\n\s*\n|\Z)", body):
        symptom, fix = _clean(m.group(1)).rstrip("."), _short(m.group(2))
        if symptom and fix:
            out.append((symptom, fix))
    return out


def _task_table(body: str) -> list[tuple[str, str]]:
    block = re.search(r"(?ms)^\|\s*Task\s*\|\s*Command\s*\|\s*\n\|[-| :]+\|\s*\n((?:\|.*\n?)+)", body)
    if not block:
        return []
    rows = []
    for line in block.group(1).splitlines():
        m = re.match(r"\|\s*(.+?)\s*\|\s*`([^`]+)`\s*\|\s*$", line)
        if m:
            rows.append((_clean(m.group(1)), m.group(2).replace("\\|", "|").strip()))
    return rows


def _steps(body: str) -> list[tuple[str, str]]:
    pairs = re.findall(r"(?m)^\d+\.\s+\*\*(.+?)\*\*\s*\n\s+`([^`\n]+)`", body)
    return [(_clean(d), c.strip()) for d, c in pairs if _command_ok(c.strip())]


def _concepts(body: str) -> list[tuple[str, str]]:
    return [(_clean(t), _short(d)) for t, d in re.findall(r"(?m)^- \*\*(.+?)\*\* — (.+)$", body)]


def _commented_commands(code: str) -> list[tuple[str, str]]:
    """(what the comment says, command) for trailing comments and "# Label:" lines."""
    out, label = [], ""
    for raw in (code or "").splitlines():
        line = raw.strip()
        if line.startswith("#"):
            text = line.lstrip("# ").strip()
            label = text[:-1] if text.endswith(":") else ""
            continue
        m = re.match(r"^(.*?\S)\s{2,}#\s+(.+)$", line) or re.match(r"^([^#'\"]*\S)\s+#\s+(.+)$", line)
        cmd, note = (m.group(1), m.group(2)) if m else (line, label)
        label = ""
        cmd, note = cmd.removeprefix("$ ").strip(), _clean(note).rstrip(".:")
        if len(note.split()) >= 3 and _command_ok(cmd) and not _RELATIVE_COMMENT.search(note):
            out.append((note, cmd))
    return out


def _first_command(code: str) -> str:
    for raw in (code or "").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "//", "--")):
            continue
        line = re.split(r"\s+#\s", line)[0].removeprefix("$ ").strip()
        return line if _command_ok(line) and len(line.split()) >= 2 else ""
    return ""


def _statement(body: str) -> str:
    """The first sentence of a section that makes sense on its own."""
    text = re.sub(r"(?s)```.*?```", " ", body)
    text = "\n\n".join(
        block for block in re.split(r"\n\s*\n", text)
        if block.strip() and not block.lstrip().startswith(("#", "|", ">", "!", "-", "*", "<", "="))
        and not re.match(r"\s*\d+\.", block)
    )
    for sentence in re.split(r"(?<=[.!?])\s+", _clean(text)):
        if (50 <= len(sentence) <= 220 and sentence.endswith(".") and not _VAGUE_OPENER.match(sentence)
                and not re.search(r"playground|\blabs?\b|this (lesson|module|course)", sentence, re.I)):
            return sentence
    return ""


def _facts(sections) -> dict[str, list[tuple[str, str]]]:
    """Every askable (subject, answer) pair in the lesson, grouped by kind."""
    facts: dict[str, list[tuple[str, str]]] = {k: [] for k in
                                               ("pitfall", "task", "step", "concept", "comment", "snippet", "point")}
    for heading, body, code, language, *_ in sections:
        heading = _clean(heading or "")
        body = _body(body)
        shell = (language or "").lower() in _SHELL_LANGS
        facts["pitfall"] += _pitfalls(body)
        facts["task"] += _task_table(body)
        facts["step"] += _steps(body)
        facts["concept"] += _concepts(body)
        if any(k in heading.lower() for k in _SKIP_HEADINGS):
            # Its commands still count; its prose is instructions, not subject matter.
            if shell and "walkthrough" not in heading.lower():
                facts["comment"] += _commented_commands(code)
            continue
        if shell:
            facts["comment"] += _commented_commands(code)
            if first := _first_command(code):
                facts["snippet"].append((heading, first))
        if point := _statement(body):
            facts["point"].append((heading, point))
    return facts


_PROMPTS = {
    "pitfall": "You hit this problem: {s}. Which action fixes it?",
    "task": "Which command does this lesson give for: {s}?",
    "step": "Walkthrough step: \"{s}\" Which command carries it out?",
    "concept": "Which description matches \"{s}\" as this lesson explains it?",
    "comment": "Which command does this: {s}?",
    "snippet": "Which command belongs to the part of the lesson on \"{s}\"?",
    "point": "Which of these does the lesson say under \"{s}\"?",
}
_EXPLAIN = {
    "pitfall": "For \"{s}\": {a}",
    "task": "{s}: {a}",
    "step": "{s} {a}",
    "concept": "{s}: {a}",
    "comment": "{a} — {s}.",
    "snippet": "The section \"{s}\" uses {a}",
    "point": "From the section \"{s}\": {a}",
}
# Commands are interchangeable as options, so they can lend distractors to each other.
_COMMAND_KINDS = ("task", "comment", "step", "snippet")


def _distractors(kind: str, subject: str, answer: str, facts, seed: str) -> list[str]:
    def usable(pairs):
        for s, a in pairs:
            # A near-duplicate subject or a command that is a form of the answer could also be right.
            if _overlap(s, subject) >= 0.6 or _clean(a).lower() == _clean(answer).lower():
                continue
            if kind in _COMMAND_KINDS and (a.startswith(answer) or answer.startswith(a)):
                continue
            yield a

    picked: list[str] = []
    pools = [facts[kind]]
    if kind in _COMMAND_KINDS:
        pools += [facts[k] for k in _COMMAND_KINDS if k != kind]
    for pool in pools:
        for a in sorted(usable(pool), key=lambda a: (_h(seed, a), a)):
            if len(picked) < _OPTIONS - 1 and _clean(a).lower() not in {_clean(p).lower() for p in picked}:
                picked.append(a)
    return picked


def _question(seed: str, prompt: str, correct: str, wrong: list[str], explanation: str) -> dict:
    options = sorted([correct, *wrong], key=lambda o: (_h(seed, "option", o), o))
    return {"question": prompt, "options": options, "answer": options.index(correct), "explanation": explanation}


def build_module_quiz(topic: str, module: str, sections=(), *, count: int = 5) -> dict:
    """Return the scored quiz for one lesson.

    ``sections`` is the lesson's (heading, body, code, code_language) tuples in order.
    """
    topic = topic or "this technology"
    module = module or topic
    key = f"{topic}::{module}"
    facts = _facts(sections or ())

    # One question of each kind in turn, the most applied kinds first.
    queues = {kind: sorted(facts[kind], key=lambda f: (_h(key, kind, f[0]), f)) for kind in _PROMPTS}
    questions: list[dict] = []
    used_answers: set[str] = set()
    used_prompts: set[str] = set()
    while len(questions) < count and any(queues.values()):
        for kind, queue in queues.items():
            while queue and len(questions) < count:
                subject, answer = queue.pop(0)
                seed = f"{key}::{kind}::{subject}"
                prompt = _PROMPTS[kind].format(s=subject)
                wrong = _distractors(kind, subject, answer, facts, seed)
                # A concept or point named inside its own answer gives the question away.
                leaks = kind in ("concept", "point") and len(subject) > 3 and subject.lower() in _clean(answer).lower()
                # A walkthrough that reuses a command may only hold two other ones.
                needed = _OPTIONS - 2 if kind in _COMMAND_KINDS else _OPTIONS - 1
                if len(wrong) < needed or answer in used_answers or prompt in used_prompts or leaks:
                    continue
                questions.append(_question(seed, prompt, answer, wrong,
                                           _clean(_EXPLAIN[kind].format(s=subject, a=answer))))
                used_answers.add(answer)
                used_prompts.add(prompt)
                break

    for prompt, correct, wrong, explanation in sorted(_FALLBACK, key=lambda t: _h(key, t[0])):
        if len(questions) >= count:
            break
        questions.append(_question(f"{key}::{prompt}", prompt.format(module=module, topic=topic),
                                   correct, list(wrong), explanation))

    return {"title": f"{module} — module quiz", "pass_score": PASS_SCORE, "questions": questions[:count]}


def quiz_for_tutorial(tutorial) -> dict:
    """The quiz for a ``Tutorial`` model instance."""
    sections = [(s.heading, s.body, s.code, s.code_language)
                for s in sorted(tutorial.sections.all(), key=lambda s: (s.order, s.pk))]
    return build_module_quiz(tutorial.topic, tutorial.title, sections)
