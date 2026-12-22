"""Run the learner's code against a lab's hidden attack and legitimate-use tests, in the existing coding sandbox.

Nothing here executes code in the Django process: `apps.labs.code_exec.grade_submission` runs the learner's files plus
the test snippets in a throwaway container (production, `SANDBOX_DOCKER` on) or in the rlimit-bounded subprocess (dev and
CI) and FAILS CLOSED when neither is available. A grader that cannot run reports "the sandbox is unavailable", never a pass.

A test is a dict `{task, kind, name, code, public}`:
  task    the lab task it belongs to
  kind    "attack" (the exploit must NOT work) or "legit" (the fix must not break normal use)
  name    short human label of the case, shown for public tests and as a category for hidden ones
  code    Python that runs with the learner's module globals in scope and raises AssertionError on failure
  public  True when the learner may run it from the console (`run-tests`)

Results are cached per (lab, hash of the learner's files): the task list is re-evaluated on every state poll and a sandbox run
is a process start.
"""

from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict

_CACHE: "OrderedDict[str, dict]" = OrderedDict()
_LOCK = threading.Lock()
_CACHE_MAX = 256
TIMEOUT_SECONDS = 20


def _compose(files: dict, order: list[str]) -> str:
    return "\n\n".join(files[p] for p in order if p in files and isinstance(files[p], str))


def run_tests(slug: str, files: dict, order: list[str], tests: list[dict], *, prelude: str = "") -> dict:
    """{"ok": bool, "error": str, "results": {test_name: (passed, message)}} for `tests` against `files`."""
    source = (prelude + "\n\n" if prelude else "") + _compose(files, order)
    key = slug + ":" + hashlib.sha256((source + "\0" + "|".join(t["name"] for t in tests)).encode("utf-8", "replace")).hexdigest()
    with _LOCK:
        hit = _CACHE.get(key)
        if hit is not None:
            _CACHE.move_to_end(key)
            return hit
    from apps.labs import code_exec

    graded = code_exec.grade_submission(
        "python", source, [{"name": t["name"], "code": t["code"], "hidden": False} for t in tests], timeout=TIMEOUT_SECONDS)
    if graded.needs_review:
        out = {"ok": False, "error": graded.error or "the grading sandbox is unavailable", "results": {}, "sandbox_down": True}
    elif not graded.ran:
        last = (graded.error or "your code did not run").strip().splitlines()[-1][:240]
        out = {"ok": False, "error": "your code does not load: " + last, "results": {}}
    elif not graded.outcomes:
        out = {"ok": False, "error": graded.error or "the test run produced no result", "results": {}}
    else:
        out = {"ok": True, "error": "", "results": {o.name: (bool(o.passed), o.message or "") for o in graded.outcomes}}
    if out.get("sandbox_down"):
        return out  # an outage is never remembered as a verdict
    with _LOCK:
        _CACHE[key] = out
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
    return out


def clear_cache() -> None:
    with _LOCK:
        _CACHE.clear()
