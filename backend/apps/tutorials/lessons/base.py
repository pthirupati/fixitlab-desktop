"""Shape of an interactive lesson.

A lesson is data plus small state predicates: a plain-language explanation, an architecture diagram, and steps the
learner works through in a simulated machine.  Lessons are Python modules (not database rows) so that they ship with
the application and are checked by the test suite, which proves for every step that an untouched machine fails it and
the documented commands pass it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

READ, RUN, TASK, QUIZ = "read", "run", "task", "quiz"


@dataclass(frozen=True)
class Step:
    id: str
    kind: str
    title: str
    say: str
    commands: tuple = ()        # run: shown to the learner; task: the solution, shown only after it passes
    expect: tuple = ()          # run: regex per command the learner has to have run
    ok_codes: tuple = (0,)      # run: exit statuses that count (a diagnostic may legitimately exit non-zero)
    how: str = ""               # how to read the output
    check: Optional[Callable] = None  # task: env -> (done, detail)
    hints: tuple = ()
    question: str = ""
    options: tuple = ()
    answer: int = -1
    explanation: str = ""


def read(sid: str, title: str, say: str) -> Step:
    return Step(sid, READ, title, say)


def run(sid: str, title: str, say: str, commands: list, expect: list, how: str = "", ok_codes: tuple = (0,)) -> Step:
    return Step(sid, RUN, title, say, commands=tuple(commands), expect=tuple(expect), how=how, ok_codes=ok_codes)


def task(sid: str, title: str, say: str, check: Callable, solution: list, hints: list, how: str = "") -> Step:
    return Step(sid, TASK, title, say, commands=tuple(solution), check=check, hints=tuple(hints), how=how)


def quiz(sid: str, title: str, question: str, options: list, answer: int, explanation: str) -> Step:
    return Step(sid, QUIZ, title, "", question=question, options=tuple(options), answer=answer, explanation=explanation)


@dataclass(frozen=True)
class Lesson:
    slug: str
    tech: str
    title: str
    level: str                  # beginner | intermediate | advanced | production
    minutes: int
    summary: str
    simple: str                 # the idea in everyday words
    analogy: str
    why: str                    # why an engineer needs it
    words: tuple                # ((term, meaning), ...)
    diagram: str                # mermaid source
    parts: tuple                # ((component, what it does, what breaks without it), ...)
    failures: tuple             # ((symptom, how to check, fix), ...)
    real_world: str
    setup: Callable             # env -> None, builds the machine for this lesson
    steps: tuple = field(default_factory=tuple)
    sim_type: str = "rhel"
    hostname: str = "lab01"
    cwd: str = "/root"
    consoles: tuple = ()        # ((console name, engine lab slug), ...), see lesson_consoles.py

    @property
    def graded_steps(self) -> tuple:
        return tuple(s for s in self.steps if s.kind != READ)
