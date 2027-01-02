"""Command drills: one small task each, typed into the lab's own shell, repeated on a spaced schedule.

Nothing is kept between requests but the learner's lines: each attempt starts a fresh host, runs the drill's setup,
replays the lines and reads the result. A drill is passed when every check holds on that host, whichever commands got
it there; an output drill also reads what the last line printed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta

from django.utils import timezone

MAX_LINES = 20
MAX_LINE = 500
# Days until a card comes back after it reaches each box; box 0 is a card that needed the answer.
INTERVALS = (0, 1, 3, 7, 21, 60)


@dataclass(frozen=True)
class Drill:
    id: str
    topic: str
    task: str
    answer: str
    setup: tuple[str, ...] = ()
    checks: tuple[tuple[str, str], ...] = ()  # (command, regular expression its output must match)
    printed: str = ""  # regular expression the last line's output must match


_LOG = ("mkdir -p /root/drill", "printf 'INFO start\\nERROR disk full\\nINFO retry\\nERROR disk full\\n' > /root/drill/app.log")

DRILLS: tuple[Drill, ...] = (
    Drill("mkdir-nested", "Files", "Create the directory /root/drill/reports/2026, including any missing parents.",
          "mkdir -p /root/drill/reports/2026", checks=(("ls -d /root/drill/reports/2026", r"^/root/drill/reports/2026/?$"),)),
    Drill("copy-file", "Files", "Copy /root/drill/app.conf to /root/drill/app.conf.bak and keep the original.",
          "cp /root/drill/app.conf /root/drill/app.conf.bak", ("mkdir -p /root/drill", "echo port=8080 > /root/drill/app.conf"),
          (("cat /root/drill/app.conf.bak", r"^port=8080$"), ("cat /root/drill/app.conf", r"^port=8080$"))),
    Drill("move-file", "Files", "Rename /root/drill/old.txt to /root/drill/new.txt.",
          "mv /root/drill/old.txt /root/drill/new.txt", ("mkdir -p /root/drill", "echo keep > /root/drill/old.txt"),
          (("cat /root/drill/new.txt", r"^keep$"), ("ls /root/drill", r"\A(?![\s\S]*old\.txt)"))),
    Drill("symlink", "Files", "Make /root/drill/current a symbolic link to /root/drill/release-2.",
          "ln -s /root/drill/release-2 /root/drill/current", ("mkdir -p /root/drill/release-2",),
          (("ls -l /root/drill", r"current -> /root/drill/release-2"),)),
    Drill("append-line", "Files", "Add the line PermitTunnel no to the end of /root/drill/sshd.extra without losing what is there.",
          "echo 'PermitTunnel no' >> /root/drill/sshd.extra", ("mkdir -p /root/drill", "echo 'UsePAM yes' > /root/drill/sshd.extra"),
          (("cat /root/drill/sshd.extra", r"\AUsePAM yes\nPermitTunnel no\s*\Z"),)),
    Drill("sed-replace", "Text", "In /root/drill/app.conf change port=8080 to port=9090 without opening an editor.",
          "sed -i 's/port=8080/port=9090/' /root/drill/app.conf",
          ("mkdir -p /root/drill", "printf 'host=db\\nport=8080\\n' > /root/drill/app.conf"),
          (("cat /root/drill/app.conf", r"\Ahost=db\nport=9090\s*\Z"),)),
    Drill("grep-count", "Text", "Print how many lines of /root/drill/app.log contain ERROR.",
          "grep -c ERROR /root/drill/app.log", _LOG, printed=r"\A\s*2\s*\Z"),
    Drill("grep-to-file", "Text", "Write only the ERROR lines of /root/drill/app.log into /root/drill/errors.log.",
          "grep ERROR /root/drill/app.log > /root/drill/errors.log", _LOG,
          (("cat /root/drill/errors.log", r"\AERROR disk full\nERROR disk full\s*\Z"),)),
    Drill("last-lines", "Text", "Print the last 2 lines of /root/drill/app.log.",
          "tail -n 2 /root/drill/app.log", _LOG, printed=r"\AINFO retry\nERROR disk full\s*\Z"),
    Drill("sort-unique", "Text", "Print each different line of /root/drill/hosts.txt once, in alphabetical order.",
          "sort -u /root/drill/hosts.txt", ("mkdir -p /root/drill", "printf 'web2\\ndb1\\nweb2\\nweb1\\n' > /root/drill/hosts.txt"),
          printed=r"\Adb1\nweb1\nweb2\s*\Z"),
    Drill("find-name", "Files", "Print the path of every file under /root/drill whose name ends in .log.",
          "find /root/drill -name '*.log'", ("mkdir -p /root/drill/a/b", "touch /root/drill/a/x.log /root/drill/a/b/y.log /root/drill/a/z.txt"),
          printed=r"\A(?![\s\S]*z\.txt)(?=[\s\S]*/x\.log)(?=[\s\S]*/y\.log)"),
    Drill("chmod-script", "Permissions", "Let the owner do everything with /root/drill/run.sh, the group read and execute it, and nobody else anything.",
          "chmod 750 /root/drill/run.sh", ("mkdir -p /root/drill", "echo 'echo ok' > /root/drill/run.sh"),
          (("stat -c %a /root/drill/run.sh", r"^750$"),)),
    Drill("chmod-secret", "Permissions", "Make /root/drill/api.key readable and writable by its owner only.",
          "chmod 600 /root/drill/api.key", ("mkdir -p /root/drill", "echo k > /root/drill/api.key", "chmod 644 /root/drill/api.key"),
          (("stat -c %a /root/drill/api.key", r"^600$"),)),
    Drill("chown-tree", "Permissions", "Give /root/drill/site and everything in it to user and group deploy.",
          "chown -R deploy:deploy /root/drill/site", ("useradd deploy", "mkdir -p /root/drill/site", "touch /root/drill/site/index.html"),
          (("stat -c %U:%G /root/drill/site", r"^deploy:deploy$"), ("stat -c %U:%G /root/drill/site/index.html", r"^deploy:deploy$"))),
    Drill("user-add", "Users", "Create the user amara.", "useradd amara", checks=(("id amara", r"uid=\d+\(amara\)"),)),
    Drill("group-add-member", "Users", "Add the user amara to the group wheel, keeping her other groups.",
          "usermod -aG wheel amara", ("useradd amara", "groupadd ops", "usermod -aG ops amara"),
          (("id amara", r"wheel"), ("id amara", r"\(ops\)"))),
    Drill("service-start", "Services", "sshd is not running on this host. Start it and leave it running.",
          "systemctl start sshd", ("systemctl stop sshd",), (("systemctl is-active sshd", r"^active$"),)),
    Drill("service-off", "Services", "Stop crond now and keep it from starting at boot.",
          "systemctl disable --now crond", checks=(("systemctl is-active crond", r"^inactive$"), ("systemctl is-enabled crond", r"^disabled$"))),
    Drill("archive", "Files", "Pack the directory /root/drill/site into the gzip archive /root/drill/site.tar.gz.",
          "tar -czf /root/drill/site.tar.gz -C /root/drill site", ("mkdir -p /root/drill/site", "echo hi > /root/drill/site/index.html"),
          (("tar -tzf /root/drill/site.tar.gz", r"index\.html"),)),
    Drill("install-package", "Packages", "Install the package tree so that the package database lists it.",
          "dnf install -y tree", ("dnf remove -y tree",), (("rpm -q tree", r"^tree-\d"),)),
)
BY_ID = {d.id: d for d in DRILLS}


def _new_host():
    from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine

    return UnifiedSimulationEngine(scenario_slug="", simulation_type="generic")


def _say(host, line: str) -> str:
    from apps.labs.playground_engine import _normalize

    return _normalize(host._handle_shell(line)).strip("\n")  # noqa: SLF001 - the terminal's own entry point


def run(drill: Drill, lines: list[str]) -> dict:
    """{"outputs": one per line, "prompt": ..., "passed": bool} for the learner's lines on a fresh host."""
    host = _new_host()
    for command in drill.setup:
        _say(host, command)
    outputs = [_say(host, line) for line in lines]
    prompt = str(getattr(host.shell, "prompt", "$ "))
    passed = bool(lines) and (not drill.printed or re.search(drill.printed, outputs[-1]) is not None)
    # The checks run after the prompt is read, so they cannot move the learner's shell.
    for command, expected in drill.checks if passed else ():
        if re.search(expected, _say(host, command).strip()) is None:
            passed = False
            break
    return {"outputs": outputs, "prompt": prompt, "passed": passed}


def public(drill: Drill, card=None) -> dict:
    return {"id": drill.id, "topic": drill.topic, "task": drill.task, "box": card.box if card else 0,
            "seen": card is not None, "due_at": card.due_at if card else None}


def queue(user) -> dict:
    """What to practise now: cards that are due, longest overdue first, then drills never tried."""
    from .models import DrillCard

    now = timezone.now()
    cards = {c.drill_id: c for c in DrillCard.objects.filter(user=user)}
    due = sorted((c for c in cards.values() if c.due_at <= now and c.drill_id in BY_ID), key=lambda c: c.due_at)
    ready = [public(BY_ID[c.drill_id], c) for c in due] + [public(d) for d in DRILLS if d.id not in cards]
    later = [c.due_at for c in cards.values() if c.due_at > now and c.drill_id in BY_ID]
    return {"ready": ready, "total": len(DRILLS), "learned": sum(1 for c in cards.values() if c.box >= 3),
            "next_due": min(later) if later else None}


def record(user, drill: Drill, *, solved: bool):
    """Move the card: a solve moves it one box on (only when it was due), asking for the answer sends it back."""
    from .models import DrillCard

    now = timezone.now()
    card, created = DrillCard.objects.get_or_create(user=user, drill_id=drill.id, defaults={"due_at": now})
    if not solved:
        card.box, card.due_at, card.lapses = 0, now + timedelta(minutes=10), card.lapses + 1
    elif created or card.due_at <= now:
        card.box = min(card.box + 1, len(INTERVALS) - 1)
        card.due_at, card.reps = now + timedelta(days=INTERVALS[card.box]), card.reps + 1
    card.save()
    return card
