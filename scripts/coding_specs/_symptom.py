"""The lab's starting state, written from its own starter code and first visible check."""
from __future__ import annotations

import re

_PY = re.compile(r"_got = \((?P<call>.*)\)\nassert _got == \((?P<want>.*)\), repr\(_got\)\s*$", re.S)
_JS = re.compile(r"const __got=\((?P<call>.*?)\); assert\(__eq\(__got, \((?P<want>.*)\)\), 'got '", re.S)
_FN = re.compile(r"(?:^|\n)\s*(?:export\s+)?(?:async\s+)?(?:def|function|class)\s+(\w+)")


def _short(text: str, limit: int = 110) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 3].rstrip() + "..."


def symptom(file: str, spec: dict) -> str:
    starter = next((f["content"] for f in spec["files"] if f["path"] == file), "")
    visible = spec.get("visible_tests") or []
    task = _short(spec.get("instructions", "").strip().split("\n")[0], 160)
    if file.endswith(".html"):
        messages = [m for t in visible for m in re.findall(r"assert\(.*,\s*'([^']+)'\)", t.get("code", ""), re.S)]
        todo = re.search(r"<!--\s*TODO:?\s*(.*?)\s*-->", starter, re.S)
        now = f"index.html still carries the note '{_short(todo.group(1))}'" if todo else "index.html is the unfinished starting page"
        names = ", ".join(t["name"] for t in visible[:3])
        tail = f"Run reports: {', '.join(messages[:3])}." if messages else f"The Run checks ({names}) are what it has to satisfy."
        return f"{now}. Task: {task} {tail}"
    if file.endswith(".sql"):
        note = next((ln.lstrip("- ").strip() for ln in starter.splitlines() if ln.startswith("--")), "")
        return (f"{file} holds the current script" + (f" ({_short(note).rstrip('.')})" if note else "")
                + f", which does not meet this requirement yet: {task}")
    fn = _FN.search(starter)
    name = f"`{fn.group(1)}`" if fn else "the required code"
    stubbed = bool(re.search(r"^\s*(pass|// TODO|# TODO|raise NotImplementedError.*|return (None|null);?)\s*$", starter, re.M))
    now = (f"{file} has only an empty stub for {name}" if stubbed
           else f"{file} has a first version of {name} that gives wrong results or misses cases")
    case = next((m for t in visible for m in [(_PY if file.endswith(".py") else _JS).search(t.get("code", ""))] if m), None)
    if case:
        return f"{now}. It must make `{_short(case['call'], 90)}` give `{_short(case['want'], 70)}`, among the other checks."
    return f"{now}. Task: {task}"
