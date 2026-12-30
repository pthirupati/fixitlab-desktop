"""Builders for the lessons in rest_dev_*.py: a compact lesson shape and the checks those lessons share."""
from __future__ import annotations

import ast

from . import track_kit
from .base import task
from .track_kit import after, has_text, see

APP = "/opt/app"


def lab(tech, level, slug, title, summary, idea, words, flow, parts, fails, real, steps, ask, files=None, setup=None,
        cwd=APP, minutes=15, **machine):
    """`idea` is (simple, analogy, why); `words` "term=meaning; ..."; `flow` "a > b > c"; `ask` is
    (question, right answer, [wrong answers], explanation).  `files` maps names (under cwd) or paths to their text."""
    simple, analogy, why = idea
    question, right, wrong, explanation = ask
    options = list(wrong)
    answer = sum(map(ord, slug)) % (len(options) + 1)
    options.insert(answer, right)
    nodes = [part.strip() for part in flow.split(" > ")]
    diagram = "flowchart LR\n" + "\n".join(f'  n{i}["{a}"] --> n{i + 1}["{b}"]' for i, (a, b) in enumerate(zip(nodes, nodes[1:])))
    if files is not None:
        setup = track_kit.files({name if name.startswith("/") else f"{cwd}/{name}": text for name, text in files.items()})
    extra = {} if setup is None else {"setup": setup}
    return track_kit.lesson(slug, tech, level, title, summary, simple, analogy, why,
                            [term.strip().replace("=", " | ", 1) for term in words.split(";")], diagram, parts, fails, real,
                            tuple(steps), (question, options, answer, explanation), minutes=minutes, cwd=cwd, **extra,
                            **machine)


def sh(sid, title, say, commands, how="", ok_codes=(0,)):
    return see(sid, title, say, [commands] if isinstance(commands, str) else list(commands), how=how, ok_codes=ok_codes)


def edit(sid, title, say, check, solution, hints):
    return task(sid, title, say, check, [solution] if isinstance(solution, str) else list(solution),
                [hints] if isinstance(hints, str) else list(hints))


def has(path, *patterns, why, lacks=(), cwd=APP):
    """The file holds every pattern and none of `lacks` (multiline regular expressions)."""
    full = path if path.startswith("/") else f"{cwd}/{path}"
    wanted = has_text(full, *patterns, why=why)
    if not lacks:
        return wanted

    def check(env):
        import re

        from .track_kit import content_of

        done, detail = wanted(env)
        if done and any(re.search(p, content_of(env, full) or "", re.M) for p in lacks):
            return False, why
        return done, detail
    return check


def finding(path, *patterns, need, why, cwd=APP):
    """A written answer that counts only after the analysis behind it: `need` is (command regex, its name)."""
    return after(has(path, *patterns, why=why, cwd=cwd), need)


def py(name, test, why, driver="", cwd=APP):
    """`test(syntax nodes)` on the learner's Python file and, where learner code can be run confined, `driver` run
    against it: `ns` holds the file's globals (its `__main__` block is not run) and a failed assert fails the task."""
    def check(env):
        from apps.labs.provisioner.simulation.py_labs import can_run_python, project_files, run_python

        from .util import text_of

        try:
            tree = ast.parse(text_of(env, f"{cwd}/{name}") or "")
            if not tree.body or not test(list(ast.walk(tree))):
                return False, why
        except (SyntaxError, ValueError, RecursionError, AttributeError, IndexError, TypeError):
            return False, why
        if driver and can_run_python():
            code = run_python(project_files(env.state, cwd), f"ns = runpy.run_path({name!r})\n" + driver)[0]
            if code != 0:
                return False, why
        return True, ""
    return check


def called(nodes, name: str) -> list:
    """Calls of `name`, written as `name(...)` or `something.name(...)`."""
    return [n for n in nodes if isinstance(n, ast.Call) and name == getattr(n.func, "attr", getattr(n.func, "id", ""))]
