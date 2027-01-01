"""Question banks and shareable packs: plain data files in the data folder.

A pack is one JSON document with multiple-choice questions, case questions (read the evidence, type the answer) and
interview questions. The learner's own bank is a pack like any other, so editing, exporting and importing use one
format. Nothing in a pack is ever run: it is parsed, copied field by field into a fresh structure and shown as text.
The banks that come with the app are read-only.
"""
from __future__ import annotations

import json
import os
import random
import re
import threading
import uuid
from pathlib import Path

from django.conf import settings

from . import question_bank_builtin

FORMAT = "fixitlab-question-pack"
MAX_BYTES = 2 * 1024 * 1024
MAX_PACKS = 100
MAX_QUESTIONS = 500  # of each kind, in one pack
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,59}")
_LOCK = threading.Lock()
KINDS = ("choice_questions", "case_questions", "interview_questions")


class PackError(ValueError):
    """The text is what the person sees."""


def _folder() -> Path:
    return Path(settings.DATA_DIR) / "question_packs"


def _text(value, where: str, limit: int, *, required: bool = True) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise PackError(f"{where} must be text")
    value = "".join(c for c in value if c in "\n\t" or c.isprintable()).strip()
    if required and not value:
        raise PackError(f"{where} is empty")
    if len(value) > limit:
        raise PackError(f"{where} is longer than {limit} characters")
    return value


def _list(value, where: str, limit: int) -> list:
    if value is None:
        return []
    if not isinstance(value, list):
        raise PackError(f"{where} must be a list")
    if len(value) > limit:
        raise PackError(f"{where} has more than {limit} entries")
    return value


def _choice(raw: dict, where: str) -> dict:
    options = [_text(o, f"{where}: an option", 300) for o in _list(raw.get("options"), f"{where}: options", 6)]
    if len(options) < 2 or len(set(options)) != len(options):
        raise PackError(f"{where} needs at least two different options")
    answer = _list(raw.get("answer"), f"{where}: answer", 6)
    if not answer or any(type(a) is not int or not 0 <= a < len(options) for a in answer):
        raise PackError(f"{where}: answer must list the numbers of the right options, counting from 0")
    return {"objective": _text(raw.get("objective"), f"{where}: objective", 120, required=False) or "general",
            "question": _text(raw.get("question"), f"{where}: question", 1000), "options": options,
            "answer": sorted(set(answer)),
            "explanation": _text(raw.get("explanation"), f"{where}: explanation", 1000, required=False)}


def _case(raw: dict, where: str) -> dict:
    accept = [_text(a, f"{where}: an accepted answer", 300) for a in _list(raw.get("accept"), f"{where}: accept", 20)]
    if not accept:
        raise PackError(f"{where} needs at least one accepted answer")
    return {"objective": _text(raw.get("objective"), f"{where}: objective", 120, required=False) or "general",
            "evidence": _text(raw.get("evidence"), f"{where}: evidence", 6000, required=False),
            "question": _text(raw.get("question"), f"{where}: question", 1000), "accept": accept,
            "explanation": _text(raw.get("explanation"), f"{where}: explanation", 1000, required=False)}


def _interview(raw: dict, where: str) -> dict:
    level = raw.get("level", 2)
    if type(level) is not int or level not in (1, 2, 3):
        raise PackError(f"{where}: level must be 1, 2 or 3")
    language = raw.get("language") or "en"
    if language not in ("en", "hi", "te"):
        raise PackError(f"{where}: language must be en, hi or te")
    keywords = [_text(k, f"{where}: a keyword", 60) for k in _list(raw.get("keywords"), f"{where}: keywords", 30)]
    return {"technology": _text(raw.get("technology"), f"{where}: technology", 60, required=False), "level": level,
            "language": language, "question": _text(raw.get("question"), f"{where}: question", 500),
            "follow_up": _text(raw.get("follow_up"), f"{where}: follow up", 500, required=False), "keywords": keywords}


_CHECK = {"choice_questions": _choice, "case_questions": _case, "interview_questions": _interview}


def validate(raw) -> dict:
    """A clean pack built from ``raw``, or PackError naming what is wrong. Unknown fields are dropped."""
    if not isinstance(raw, dict) or raw.get("format") != FORMAT:
        raise PackError("This is not a FixItLab question pack")
    if raw.get("version") != 1:
        raise PackError("This pack was made by a newer version of FixItLab")
    pack_id = raw.get("id")
    if not isinstance(pack_id, str) or not _ID.fullmatch(pack_id):
        raise PackError("The pack id must be lower-case letters, digits and hyphens (60 at most)")
    pack = {"format": FORMAT, "version": 1, "id": pack_id, "title": _text(raw.get("title"), "The title", 120),
            "description": _text(raw.get("description"), "The description", 1000, required=False),
            "author": _text(raw.get("author"), "The author", 120, required=False),
            "certification": _text(raw.get("certification"), "The certification", 80, required=False)}
    for kind in KINDS:
        rows, used = [], set()
        for number, item in enumerate(_list(raw.get(kind), kind.replace("_", " "), MAX_QUESTIONS), start=1):
            where = f"{kind.split('_')[0].title()} question {number}"
            if not isinstance(item, dict):
                raise PackError(f"{where} is not a question")
            clean = _CHECK[kind](item, where)
            qid = item.get("id")
            if not isinstance(qid, str) or not _ID.fullmatch(qid) or qid in used:
                qid = uuid.uuid4().hex[:12]
            used.add(qid)
            rows.append({"id": qid, **clean})
        pack[kind] = rows
    return pack


def parse(text: str) -> dict:
    if len(text.encode("utf-8", "replace")) > MAX_BYTES:
        raise PackError("The file is larger than 2 MB")
    try:
        raw = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise PackError("The file is not readable JSON") from exc
    return validate(raw)


def _read(path: Path) -> dict | None:
    try:
        if path.is_symlink() or path.stat().st_size > MAX_BYTES:
            return None
        pack = parse(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, PackError):
        return None
    return pack if pack["id"] == path.stem else None


def _builtin() -> dict[str, dict]:
    return {p["id"]: p for p in question_bank_builtin.packs()}


def own_packs() -> list[dict]:
    folder = _folder()
    if not folder.is_dir():
        return []
    return [p for p in (_read(path) for path in sorted(folder.glob("*.json"))) if p]


def get(pack_id: str) -> dict | None:
    if pack_id in _builtin():
        return {**_builtin()[pack_id], "read_only": True}
    if not _ID.fullmatch(pack_id or ""):
        return None
    pack = _read(_folder() / f"{pack_id}.json")
    return {**pack, "read_only": False} if pack else None


def listing() -> list[dict]:
    rows = [(p, False) for p in own_packs()] + [(p, True) for p in _builtin().values()]
    return [{"id": p["id"], "title": p["title"], "description": p["description"], "author": p["author"],
             "certification": p["certification"], "read_only": read_only,
             **{kind: len(p[kind]) for kind in KINDS}} for p, read_only in rows]


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(part, path)


def save(raw: dict, *, replace: bool) -> dict:
    """Store a validated pack. Without ``replace`` an existing pack of the same id is left alone."""
    pack = validate(raw)
    if pack["id"].startswith("builtin-"):
        raise PackError("That id belongs to the banks that come with the app. Choose another id.")
    path = _folder() / f"{pack['id']}.json"
    with _LOCK:
        if path.exists() and not replace:
            raise PackError(f"A pack with the id {pack['id']} is already installed")
        if not path.exists() and len(own_packs()) >= MAX_PACKS:
            raise PackError(f"You can keep {MAX_PACKS} packs. Remove one first.")
        if len(json.dumps(pack, ensure_ascii=False).encode()) > MAX_BYTES:
            raise PackError("The pack is larger than 2 MB")
        _write(path, pack)
    return {**pack, "read_only": False}


def delete(pack_id: str) -> bool:
    if not _ID.fullmatch(pack_id or ""):
        return False
    with _LOCK:
        path = _folder() / f"{pack_id}.json"
        if not path.is_file():
            return False
        path.unlink()
        results = _results()
        if results.pop(pack_id, None) is not None:
            _write(_folder() / "results" / "results.json", results)
    return True


# --- practice and the skill map ----------------------------------------------------------------
def _results() -> dict:
    try:
        data = json.loads((_folder() / "results" / "results.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def quiz(pack_id: str, *, objective: str = "", size: int = 10) -> list[dict]:
    """Questions to answer, without their answers."""
    pack = get(pack_id)
    if pack is None:
        raise PackError("No such pack")
    rows = [("choice", q) for q in pack["choice_questions"]] + [("case", q) for q in pack["case_questions"]]
    rows = [(k, q) for k, q in rows if not objective or q["objective"] == objective]
    random.shuffle(rows)
    return [{"kind": kind, "id": q["id"], "objective": q["objective"], "question": q["question"],
             **({"options": q["options"], "several": len(q["answer"]) > 1} if kind == "choice"
                else {"evidence": q["evidence"]})}
            for kind, q in rows[: max(1, min(50, size))]]


def _plain(value: str) -> str:
    """How a typed answer is compared: case, spacing and a closing full stop do not matter."""
    return " ".join(value.casefold().split()).rstrip(".")


def grade(pack_id: str, answers: list) -> dict:
    """``answers``: [{"kind", "id", "answer": [indices] | text}]. Records the score per objective."""
    pack = get(pack_id)
    if pack is None:
        raise PackError("No such pack")
    by_key = {("choice", q["id"]): q for q in pack["choice_questions"]}
    by_key.update({("case", q["id"]): q for q in pack["case_questions"]})
    rows, seen = [], set()
    for item in _list(answers, "answers", 50):
        if not isinstance(item, dict):
            continue
        key = (item.get("kind"), item.get("id"))
        if not all(isinstance(k, str) for k in key) or key not in by_key or key in seen:
            continue
        seen.add(key)
        question, given = by_key[key], item.get("answer")
        if key[0] == "choice":
            chosen = sorted({a for a in given if type(a) is int}) if isinstance(given, list) else []
            right = chosen == question["answer"]
            expected = [question["options"][i] for i in question["answer"]]
        else:
            right = isinstance(given, str) and _plain(given) in {_plain(a) for a in question["accept"]}
            expected = question["accept"][:1]
        rows.append({"kind": key[0], "id": key[1], "objective": question["objective"], "correct": right,
                     "expected": expected, "explanation": question["explanation"]})
    if not rows:
        raise PackError("No answers to grade")
    with _LOCK:
        results = _results()
        mine = results.setdefault(pack_id, {})
        for row in rows:
            # The latest answer to each question is what counts, so the map shows where the learner is now.
            mine[f"{row['kind']}:{row['id']}"] = [row["objective"], bool(row["correct"])]
        _write(_folder() / "results" / "results.json", results)
    return {"correct": sum(r["correct"] for r in rows), "total": len(rows), "rows": rows}


def skill_map(pack_id: str) -> list[dict]:
    pack = get(pack_id)
    if pack is None:
        raise PackError("No such pack")
    questions = {f"choice:{q['id']}": q["objective"] for q in pack["choice_questions"]}
    questions.update({f"case:{q['id']}": q["objective"] for q in pack["case_questions"]})
    answered = _results().get(pack_id) or {}
    out: dict[str, dict] = {}
    for key, objective in questions.items():
        row = out.setdefault(objective, {"objective": objective, "questions": 0, "answered": 0, "correct": 0})
        row["questions"] += 1
        if key in answered:
            row["answered"] += 1
            row["correct"] += bool(answered[key][1])
    return sorted(out.values(), key=lambda r: r["objective"])


# --- interviews --------------------------------------------------------------------------------
# Used when a question came without a follow-up, so the interviewer never asks an empty one.
_FOLLOW_UP = {"en": "Can you give me an example from your own work?", "hi": "क्या आप अपने काम से कोई उदाहरण दे सकते हैं?",
              "te": "మీ స్వంత పని నుండి ఒక ఉదాహరణ చెప్పగలరా?"}


def interview_entries(language: str, topics_of) -> list[tuple[str, dict]]:
    """The learner's interview questions in one language as (topic, entry) for the dialogue engine.

    ``topics_of(names)`` maps a technology name to the engine's topics.
    """
    out = []
    for pack in own_packs():
        for q in pack["interview_questions"]:
            if q["language"] != language:
                continue
            topics = topics_of([q["technology"]]) if q["technology"] else []
            out.append((topics[0] if topics else "", {
                "id": f"pack.{pack['id']}.{q['id']}", "level": q["level"], "topic": topics[0] if topics else "general",
                "q": q["question"], "probe": q["follow_up"] or _FOLLOW_UP[language], "keywords": q["keywords"], "simple": "",
            }))
    return out


# --- backup ------------------------------------------------------------------------------------
def export_all() -> dict:
    if not getattr(settings, "DATA_DIR", None):  # packs are files on the desktop
        return {"packs": [], "results": {}}
    return {"packs": own_packs(), "results": _results()}


def restore_all(data) -> int:
    """Add the packs of a backup that are not installed here; existing ones are left as they are."""
    if not isinstance(data, dict) or not getattr(settings, "DATA_DIR", None):
        return 0
    added = 0
    for raw in (data.get("packs") or [])[:MAX_PACKS]:
        try:
            save(raw, replace=False)
            added += 1
        except (PackError, OSError, TypeError):
            continue
    saved = data.get("results")
    if isinstance(saved, dict) and len(json.dumps(saved)) <= MAX_BYTES:
        with _LOCK:
            results = _results()
            for pack_id, rows in saved.items():
                if _ID.fullmatch(str(pack_id)) and isinstance(rows, dict):
                    clean = {str(k)[:80]: [str(v[0])[:120], bool(v[1])] for k, v in rows.items()
                             if isinstance(v, list) and len(v) == 2}
                    results[pack_id] = {**clean, **results.get(pack_id, {})}
            _write(_folder() / "results" / "results.json", results)
    return added
