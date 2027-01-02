"""Ticket titles and the recommended core of the catalogue (docs/catalog-rules.md).

Both are derived when the catalogue is seeded, so scenario.yaml keeps what its author wrote and no slug changes.
"""
from __future__ import annotations

import collections
import re

CORE_SIZE = 500
TITLE_MAX = 90

# Families whose graded title is the name of one piece of work, not a list of faults.
SINGLE_FAMILIES = frozenset({"crosstech", "fleet", "dcim", "practice_java_labs"})
_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_LEVELS = ("easy", "medium", "hard", "expert")


def is_glued(title: str) -> bool:
    """A title that strings several faults together: "A / B", "A, B and C" or "Topic: a, b and c"."""
    title = str(title or "")
    return " / " in title or bool(re.search(r"^[^,]{3,}, [^,]+.* and .", title))


def _section(description: str, name: str) -> str:
    match = re.search(rf"^{name}:[ \t]*(.*?)(?=^[A-Z][A-Z ]{{3,}}:|\Z)", description, re.M | re.S)
    return match[1].strip() if match else ""


def _sentences(text: str) -> list[str]:
    # A sentence may open with a capital, a number, a quote or a host or table name (shop.corp, visits_owners).
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z`\\\d\"']|[a-z]+[._-][a-z])", " ".join(text.split())) if s.strip()]


def reports(description: str, title: str, faults: int) -> list[str]:
    """One opening sentence per fault the ticket reports, in the ticket's order; [] when they cannot be told apart."""
    description = str(description or "")
    tickets = re.findall(r"^TICKET [A-Z] \((.*?)\):[ \t]*(.*?)(?=\n\s*\n|\Z)", description, re.M | re.S)
    if tickets:
        found = []
        for name, body in tickets:
            usable = [s for s in _sentences(body) if not re.match(r"[\w-]+ is an? |.*\bha(s|ve) raised\b|A team ", s)]
            first = usable[0] if usable else name
            found.append(name if first.startswith(name[:30]) else first)
        return found
    for name in ("SYMPTOM", "TICKET"):
        text = _section(description, name)
        if not text:
            continue
        numbered = re.split(r"(?:^|\s)(?:\((\d)\)|(\d)\.) (?=[A-Z`\\\"'a-z])", " ".join(text.split()))
        if len(numbered) > 3:
            items = [chunk for chunk in numbered[3::3]]
            return [_sentences(item)[0] for item in items if item.strip()]
        found = _sentences(text)
        # Prose is one sentence per fault only when the counts agree; otherwise just the opening one is certain.
        return found if len(found) == faults else found[:1]
    return []


def _whole(head: str) -> bool:
    """A cut must not leave a quotation or a bracket open."""
    return len(re.findall(r"(?<![a-z])'|'(?![a-z])", head)) % 2 == 0 and head.count('"') % 2 == 0 and head.count("(") == head.count(")")


def shorten(sentence: str) -> str:
    """The symptom as a one-line title: labels, asides and explanations of the cause are dropped."""
    text = re.sub(r"^(`[^`]+`|Ticket [A-Z]+-\d+|[A-Z][a-z]+(?: [a-z]+)?): ", "", " ".join(str(sentence).split()))
    text = re.sub(r" \([^()]*\)", "", text).replace("`", "").rstrip(" .!?")
    for mark in (": ", "; ", " because ", " since "):
        head = text.split(mark, 1)[0]
        if len(head) >= 25 and _whole(head):
            text = head
    for mark in (", but ", ", so ", ", and ", ", which ", " although ", " but ", " while ", " so that ", ", ", " and ",
                 " that ", " when ", " until ", " after ", " with "):
        if len(text) <= TITLE_MAX:
            break
        head = text.split(mark, 1)[0]
        if 30 <= len(head) <= TITLE_MAX and _whole(head):
            text = head
    if len(text) > TITLE_MAX:
        text = text[:TITLE_MAX - 3].rsplit(" ", 1)[0] + "..."
    text = text.rstrip(",;:")
    return text[:1].upper() + text[1:]


def _fault_count(description: str, title: str) -> int:
    match = re.search(r"\b(two|three|four|five|six|\d)\s+(?:separate )?(?:problems|tickets|reports)", description, re.I)
    if match:
        return _WORDS.get(match[1].lower()) or int(match[1])
    if " / " in title:
        return title.count(" / ") + 1
    body = title.split(": ", 1)[-1]
    return len(re.split(r", | and ", body)) if is_glued(title) else 1


def ticket_titles(labs: list[dict]) -> dict[str, str]:
    """{slug: ticket title} for the labs of one catalogue whose authored title strings faults together.

    A lab is named after one of the symptoms its ticket reports: the one fewest earlier labs of its technology are
    named after, so that a fault shared by many labs does not head them all. The ticket itself still lists every report.
    """
    used: collections.Counter = collections.Counter()
    titles = {}
    for lab in sorted(labs, key=lambda item: item["slug"]):
        family, title = lab.get("family") or "", lab.get("title") or ""
        if not family or family in SINGLE_FAMILIES or not is_glued(title):
            continue
        description = lab.get("description") or ""
        count = _fault_count(description, title)
        found = [shorten(s) for s in reports(description, title, count)]
        found = [s for s in found if len(s) >= 12]
        if not found:
            continue
        head = min(found, key=lambda s: used[lab.get("technology"), s])
        used[lab.get("technology"), head] += 1
        more = max(count, len(found)) - 1
        titles[lab["slug"]] = f"{head} (+{more} more)" if more > 0 else head
    return titles


def _spread(labs: list[dict]) -> list[dict]:
    """Easy before hard, taking the topics in turn within each level."""
    seen: collections.Counter = collections.Counter()
    keyed = []
    for lab in sorted(labs, key=lambda item: item["slug"]):
        level = _LEVELS.index(lab["difficulty"]) if lab.get("difficulty") in _LEVELS else len(_LEVELS)
        turn = seen[lab.get("category"), level]
        seen[lab.get("category"), level] += 1
        keyed.append(((turn, level, lab["slug"]), lab))
    return [lab for _, lab in sorted(keyed, key=lambda pair: pair[0])]


def _ranked(labs: list[dict]) -> list[dict]:
    """A technology's candidates, best first: single-fault labs, then one lab per practice set, then other composites."""
    sets: dict[str, list[dict]] = {}
    singles, glued = [], []
    for lab in labs:
        if lab.get("practice_set"):
            sets.setdefault(lab["practice_set"], []).append(lab)
        elif is_glued(lab.get("authored_title")):
            glued.append(lab)
        else:
            singles.append(lab)
    representatives = [min(members, key=lambda item: (is_glued(item.get("authored_title")), item.get("set_number") or 0,
                                                     item["slug"]))
                       for members in sets.values()]
    return _spread(singles) + _spread(representatives) + _spread(glued)


def core_set(labs: list[dict], size: int = CORE_SIZE) -> set[str]:
    """Slugs of the recommended core: technologies take turns until ``size`` labs are chosen.

    At most one lab of a practice set is ever in it. ``labs`` are the scored labs open to everyone.
    """
    by_technology: dict[str, list[dict]] = {}
    for lab in labs:
        by_technology.setdefault(lab.get("technology_slug") or lab.get("technology") or "", []).append(lab)
    queues = [_ranked(by_technology[name]) for name in sorted(by_technology)]
    chosen: set[str] = set()
    titles: set[str] = set()
    turn = 0
    while len(chosen) < size and any(turn < len(queue) for queue in queues):
        for queue in queues:
            # Two labs that would read the same in the list are not both recommended.
            if turn < len(queue) and len(chosen) < size and queue[turn].get("title") not in titles:
                chosen.add(queue[turn]["slug"])
                titles.add(queue[turn].get("title"))
        turn += 1
    return chosen
