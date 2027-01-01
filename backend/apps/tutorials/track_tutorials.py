"""Written tutorials built from the hand-authored interactive lessons.

Each infrastructure technology has a tested beginner-to-production lesson track
(``apps.tutorials.lessons``): the idea, its parts, a diagram, commands, failures,
real-world use and a question. The same material is published here as readable
tutorials, so the library and the website carry it too. Command output is
produced by running the lesson's commands on its simulated machine, never typed
by hand.
"""
from __future__ import annotations

import logging
import re
from functools import lru_cache

from .quiz_bank import PASS_SCORE

logger = logging.getLogger(__name__)

# Lesson technology -> (tutorial topic, course slug prefix, playground)
TECHNOLOGIES: dict[str, tuple[str, str, str]] = {
    "NVIDIA GPU": ("GPU", "nvidia-gpu", "gpu"),
    "AMD GPU": ("AMD GPU", "amd-gpu", ""),
    "AI infrastructure": ("AI Infrastructure", "ai-infrastructure", "gpu"),
    "AI/ML": ("AI/ML", "ai-ml", "python"),
    "Kubernetes": ("Kubernetes", "kubernetes", "kubernetes"),
    "Docker": ("Docker", "docker", "docker"),
    "Linux": ("Linux", "linux", "linux"),
    "RHEL": ("RHEL Linux", "rhel", "linux"),
    "Shell scripting": ("Bash", "shell-scripting", "bash"),
    "Windows": ("Windows", "windows", ""),
    "VMware": ("VMware", "vmware", ""),
    "OpenStack": ("OpenStack", "openstack", ""),
    "Bare metal": ("Bare Metal", "bare-metal", "baremetal"),
    "Datacenter": ("Datacenter", "datacenter", ""),
    "NetApp": ("NetApp", "netapp", ""),
    "Dell EMC": ("Dell EMC", "dell-emc", ""),
    "Commvault": ("Commvault", "commvault", ""),
    "Networking": ("Networking", "networking", "networking"),
    "Nmap": ("Nmap", "nmap", ""),
    "Wireshark": ("Wireshark", "wireshark", ""),
    "AWS": ("AWS", "aws", "aws"),
    "Azure": ("Azure", "azure", ""),
    "GCP": ("GCP", "gcp", ""),
    "Terraform": ("Terraform", "terraform", "terraform"),
    "GitOps": ("GitOps", "gitops", ""),
    "DevSecOps": ("DevSecOps", "devsecops", ""),
    "SOC": ("SOC", "soc", ""),
    "OpenTelemetry": ("OpenTelemetry", "opentelemetry", ""),
    "Service mesh": ("Service Mesh", "service-mesh", "kubernetes"),
    "Forward deployed engineering": ("Forward Deployed Engineering", "fde", ""),
}

# Lesson level -> (difficulty, level track)
_LEVELS = {
    "beginner": ("beginner", "beginner"),
    "intermediate": ("intermediate", "intermediate"),
    "advanced": ("advanced", "advanced"),
    "production": ("advanced", "enterprise"),
}

_MAX_LINES = 24
SIMULATOR_NOTE = ("> [!NOTE] The output shown here comes from the FixItLab simulator. Names, versions, sizes and "
                  "timings on your own systems will differ.")


def cell(text: str) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def table(head: tuple, rows) -> str:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(cell(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def shell_block(command: str, output: str) -> str:
    lines = output.strip("\n").rstrip().replace("```", "'''").split("\n") if output.strip() else []
    if len(lines) > _MAX_LINES:
        lines = lines[:_MAX_LINES] + [f"... ({len(lines) - _MAX_LINES} more lines)"]
    return "\n".join(["```bash", f"$ {command}", *lines, "```"])


def _outputs(lesson) -> dict:
    """Step id -> [{cmd, output}], empty when the lesson machine cannot be built."""
    try:
        from .lesson_runtime import reference_outputs

        return reference_outputs(lesson.slug)
    except Exception:  # the tutorial is still useful without the printed output
        logger.warning("no reference output for lesson %s", lesson.slug, exc_info=True)
        return {}


def _sequence(steps) -> str:
    lines = ["```mermaid", "sequenceDiagram", "    participant You", "    participant M as Lab machine"]
    for step in steps:
        title = re.sub(r"[;:#<>\"]", " ", step.title).strip()
        lines.append(f"    You->>M: {title}")
    return "\n".join([*lines, "```"])


def _walkthrough(lesson, steps) -> str:
    shown = _outputs(lesson)
    diagram = lesson.diagram.lstrip()
    lines = ["Work through the steps in order. Each one shows the commands and what they print.", "", SIMULATOR_NOTE]
    if not diagram.startswith("sequenceDiagram"):  # one flow of the steps, unless the lesson is one already
        lines += ["", _sequence(steps)]
    for number, step in enumerate(steps, 1):
        lines += ["", f"### {number}. {step.title}", "", step.say]
        printed = shown.get(step.id) or [{"cmd": command, "output": ""} for command in step.commands]
        for entry in printed:
            lines += ["", shell_block(entry["cmd"], entry["output"])]
        if step.how:
            lines += ["", f"**Reading the result.** {step.how}"]
    return "\n".join(lines)


def plain(text: str) -> str:
    """Quiz wording is shown as it is, so markdown marks are dropped."""
    return str(text).replace("`", "").replace("**", "")


def question(prompt: str, right: str, others, why: str) -> dict:
    """A multiple choice question; where the right answer sits depends only on the wording."""
    prompt, right = plain(prompt), plain(right)
    options = [o for o in dict.fromkeys(plain(other) for other in others) if o != right][:3]
    answer = sum(map(ord, prompt + right)) % (len(options) + 1)
    options.insert(answer, right)
    return {"question": prompt, "options": options, "answer": answer, "explanation": why}


def _rotate(rows: list, at: int) -> list:
    return rows[at:] + rows[:at]


def _quiz(lesson, title: str) -> dict:
    """The lesson's own question first, then questions on its failures, parts and terms."""
    ask = next(s for s in lesson.steps if s.kind == "quiz")
    questions = [{"question": plain(ask.question), "options": [plain(o) for o in ask.options], "answer": ask.answer,
                  "explanation": plain(ask.explanation)}]
    failures, parts, words = list(lesson.failures), list(lesson.parts), list(lesson.words)
    for i, (symptom, check, fix) in enumerate(failures[:2]):
        questions.append(question(f"{symptom}. What is the right fix?", fix,
                                  [f for _, _, f in _rotate(failures, i + 1)], f"Check first: {check}. Then: {fix}."))
    for i, (part, does, _) in enumerate(parts[:1]):
        questions.append(question(f"What does this part do: {part}?", does,
                                  [d for _, d, _ in _rotate(parts, i + 1)], f"{part}: {does}."))
    for i, (term, meaning) in enumerate(words):
        questions.append(question(f"Which term means: {meaning}?", term,
                                  [t for t, _ in _rotate(words, i + 1)], f"{term}: {meaning}."))
    # A short table cannot offer enough choices; the terms further down the list take its place.
    questions = questions[:1] + [q for q in questions[1:] if len(q["options"]) >= 3]
    return {"title": f"{title}: check your understanding", "pass_score": PASS_SCORE, "questions": questions[:5]}


def _sections(lesson, title: str) -> list[dict]:
    steps = [s for s in lesson.steps if s.kind in ("run", "task")]
    overview = "\n\n".join([
        lesson.summary,
        "### What it is", lesson.simple,
        "### A comparison that helps", lesson.analogy,
        "### Why it matters", lesson.why,
    ])
    concepts = "\n\n".join([
        "### Terms used here", table(("Term", "Meaning"), lesson.words),
        "### Architecture", f"```mermaid\n{lesson.diagram.strip()}\n```",
        table(("Part", "What it does", "What breaks without it"), lesson.parts),
    ])
    pitfalls = "\n\n".join([
        "> [!WARNING] Read the evidence before you change anything, and change one thing at a time.",
        table(("Symptom", "How to check", "Fix"), lesson.failures),
    ])
    practice = "\n\n".join([
        f"The interactive lesson **{lesson.title}** in the FixItLab Desktop app gives you this machine to type "
        "on and checks your work.",
        "> [!TIP] Try each step yourself before reading the commands.",
        "### Do it without looking",
        "\n".join(f"- {s.say}" for s in steps if s.kind == "task") or "- Repeat the walkthrough from memory.",
    ])
    out = [
        {"heading": "Overview", "body": overview},
        {"heading": "Key concepts and architecture", "body": concepts},
        {"heading": "Hands-on walkthrough", "body": _walkthrough(lesson, steps)},
        {"heading": "Common pitfalls & fixes", "body": pitfalls},
        {"heading": "Practice & assess", "body": practice},
        {"heading": "Key takeaways", "body": f"### In real work\n\n{lesson.real_world}"},
    ]
    out[4]["quiz_json"] = _quiz(lesson, title)
    return out


@lru_cache(maxsize=None)
def _built() -> tuple:
    from .lessons import LESSONS

    specs, position = [], {}
    for lesson in LESSONS:
        if lesson.tech not in TECHNOLOGIES:
            continue
        topic, prefix, playground = TECHNOLOGIES[lesson.tech]
        number = position[lesson.tech] = position.get(lesson.tech, 0) + 1
        difficulty, level = _LEVELS[lesson.level]
        title = f"{topic}: {lesson.title}"[:200]
        specs.append({
            "slug": f"track-{lesson.slug}"[:255],
            "title": title,
            "summary": lesson.summary[:300],
            "topic": topic,
            "difficulty": difficulty,
            "level_track": level,
            "estimated_minutes": lesson.minutes,
            "playground_slug": playground,
            "scenario_slug": "",
            "order": 1500 + len(specs),
            "course_slug": f"{prefix}-track",
            "course_title": f"{lesson.tech}: beginner to production",
            "module_order": number,
            "seo_title": title[:200],
            "seo_description": lesson.summary[:320],
            "seo_keywords": f"{topic.lower()}, {level}, tutorial",
            "sections": _sections(lesson, title),
        })
    return tuple(specs)


def build_track_specs() -> list[dict]:
    """Tutorial specs for the seeder; copies, so the cached ones are never altered."""
    return [{**spec, "sections": [dict(s) for s in spec["sections"]]} for spec in _built()]
