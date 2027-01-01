"""Shape of the topic coding labs (scripts/dev_coding_*.py, written by dev_lab_authoring.py).

The learner edits one file that runs for real in the code sandbox; graders assert on behaviour.
"""
from __future__ import annotations

import textwrap

LABS: list[dict] = []
# technology -> (file, language, runtime, linked tutorial, what the editor offers)
SHAPES = {
    "python": ("solution.py", "python", "", "python-devops-zero-hero", "Python in the editor, standard library only"),
    "data-science": ("solution.py", "python", "", "data-science-zero-hero", "Python in the editor, standard library only"),
    "javascript": ("solution.js", "javascript", "node-api", "javascript-language-zero-hero", "JavaScript in the editor"),
    "nodejs": ("app.js", "javascript", "node-api", "nodejs-zero-hero", "Node-style JavaScript in the editor, with in-memory core modules"),
    "react": ("App.jsx", "javascript", "react", "react-frontend-zero-hero", "React with JSX in the editor"),
}


def _clean(text: str) -> str:
    return textwrap.dedent(text).strip("\n") + "\n"


def add(tech: str, slug: str, difficulty: str, title: str, *, ticket: str, task: str, starter: str, solution: str,
        visible: list, hidden: list, hints: list, learn: list, limits: str = "", prelude: str = "") -> None:
    if len(hints) != 4:
        raise ValueError(f"{slug}: four hints, the fifth is the reference")
    head = _clean(prelude) if prelude else ""
    LABS.append({"tech": tech, "slug": slug, "difficulty": difficulty, "title": title, "ticket": ticket, "task": " ".join(task.split()),
                 "starter": _clean(starter), "solution": _clean(solution), "hints": hints, "learn": learn, "limits": limits,
                 "visible": [(n, head + _clean(c)) for n, c in visible], "hidden": [(n, head + _clean(c)) for n, c in hidden]})


def references() -> dict:
    """slug -> {file: a correct solution}, for scripts/coding_lab_audit.py."""
    return {x["slug"]: {SHAPES[x["tech"]][0]: x["solution"]} for x in load()}


def load() -> list[dict]:
    import dev_coding_js  # noqa: F401
    import dev_coding_python  # noqa: F401

    return LABS
