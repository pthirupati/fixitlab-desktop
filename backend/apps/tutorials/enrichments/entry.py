"""Shape of one tutorial's hand-written depth."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Entry:
    explain: str                 # concept, why and architecture (markdown)
    example: str                 # a worked example with real reasoning (markdown)
    failures: tuple              # ((symptom, how to check, fix), ...)
    real: str                    # where this shows up in real work
    quiz: tuple                  # ((question, right answer, (wrong, ...), explanation), ...)
    commands: str = ""           # commands for a real system, commented with what to look for
    diagram: str = ""            # plain-text topology or flow
    machine: str = ""            # slug of the lesson whose simulated machine runs `run`
    run: tuple = ()              # commands whose output is printed by the simulator
