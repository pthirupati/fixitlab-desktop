"""Builder for 'fix the vulnerable code' labs: hidden attack payloads AND hidden legitimate-use cases run in the sandbox.

A code lab declares starter files, helper source (fixtures and checkers, re-declared inside every test so the learner's
code cannot shadow them), and a list of tests `T(task, kind, name, code, public)`:

  kind "attack"  the exploit must not work (the test asserts the harm did not happen)
  kind "legit"   normal use must keep working (a fix that blocks everything fails these)

A task is done when every attack test of that task passes AND every legit test of that task passes. The last task also needs
every earlier task done. A global constraint asserts no legitimate case anywhere is broken (collateral damage).
"""

from __future__ import annotations

import textwrap

from . import secops_sandbox
from .secops_labs import register_lab

SANDBOX_NOTE = ("Your files run in the same sandbox as the coding labs (a container with no network in production, an "
                "rlimit-bounded subprocess in development); if it is unavailable the check fails closed instead of passing. Like every coding lab, "
                "the hidden cases live in the harness file inside that sandbox, so code that reads its own sandbox could see them: that is cheating, "
                "and the grading here is not designed to stop it.")


def T(task: str, kind: str, name: str, code: str, public: bool = False) -> dict:
    return {"task": task, "kind": kind, "name": name, "code": textwrap.dedent(code).strip("\n"), "public": public}


def _evaluate(state: dict, slug: str, order: list[str], tests: list[dict], helpers: str, prelude: str = "") -> dict:
    full = [{**t, "code": helpers + "\n" + t["code"], "name": f"{t['task']}:{t['kind']}:{t['name']}"} for t in tests]
    return secops_sandbox.run_tests(slug, {p: state["files"].get(p, "") for p in order}, order, full, prelude=prelude)


def _describe(failures: list[dict], res: dict) -> str:
    atk = [f for f in failures if f["kind"] == "attack"]
    leg = [f for f in failures if f["kind"] == "legit"]
    if atk:
        return f"an attack still works: {atk[0]['name']}" + (f" (+{len(atk) - 1} more attack case(s))" if len(atk) > 1 else "")
    f = leg[0]
    msg = res["results"].get(f"{f['task']}:{f['kind']}:{f['name']}", (False, ""))[1]
    return f"your change breaks normal use: {f['name']}" + (f" ({msg})" if msg else "")


def public_listing(tests: list[dict], helpers: str, prelude: str = "") -> str:
    head = ["# The cases `run-tests` runs. The grader runs more of the same kinds with different inputs: an attack variant you",
            "# did not see and legitimate inputs a lazy fix would break. Each case raises AssertionError when it fails.", ""]
    if prelude:
        head += ["# --- sandbox prelude: runs BEFORE your code (stand-ins for libraries and system calls) ---------", prelude.strip("\n"), ""]
    head += ["# --- helpers (fixtures and checkers) -------------------------------------------------", helpers.strip("\n"), ""]
    for t in tests:
        if t["public"]:
            head += [f"# --- {t['task']} / {t['kind']}: {t['name']}", t["code"], ""]
    return "\n".join(head)


def code_lab(slug: str, *, title: str, ticket: str, starter: dict, order: list[str], helpers: str, tests: list[dict],
             task_defs: list[tuple[str, str, str]], limits: list[str], open_file: str, grading: str, prelude: str = "",
             extra_files: dict | None = None, extra_readonly: tuple = ()) -> None:
    """task_defs: [(task_id, text, hint)]; tests carry the task id."""
    helpers = textwrap.dedent(helpers).strip("\n")
    files = dict(starter)
    prelude = textwrap.dedent(prelude).strip("\n")
    files["public_tests.py"] = public_listing(tests, helpers, prelude)
    files.update(extra_files or {})

    def pred_for(index: int):
        tid = task_defs[index][0]
        last = index == len(task_defs) - 1

        def pred(state: dict) -> tuple[bool, str]:
            res = _evaluate(state, slug, order, tests, helpers, prelude)
            if not res["ok"]:
                return False, res["error"]
            fails = [t for t in tests if t["task"] == tid
                     and not res["results"].get(f"{t['task']}:{t['kind']}:{t['name']}", (False, ""))[0]]
            if fails:
                return False, _describe(fails, res)
            if last:
                for earlier in range(index):
                    ok, why = pred_for(earlier)(state)
                    if not ok:
                        return False, f"finish the earlier task first: {why}"
            return True, ""
        return pred

    def no_collateral(state: dict) -> tuple[bool, str]:
        res = _evaluate(state, slug, order, tests, helpers, prelude)
        if not res["ok"]:
            return False, res["error"]
        broken = [t for t in tests if t["kind"] == "legit" and not res["results"].get(f"{t['task']}:{t['kind']}:{t['name']}", (False, ""))[0]]
        return (not broken), (f"normal use is broken: {broken[0]['name']}" if broken else "")

    def run_public(state: dict, args: list) -> tuple[int, str]:
        pub = [t for t in tests if t["public"]]
        res = _evaluate(state, slug, order, pub, helpers, prelude)
        if not res["ok"]:
            return 1, res["error"]
        rows, bad = [], 0
        for t in pub:
            ok, msg = res["results"].get(f"{t['task']}:{t['kind']}:{t['name']}", (False, "did not run"))
            bad += not ok
            rows.append(f"{'PASS' if ok else 'FAIL'}  [{t['kind']:<6}] {t['name']}" + ("" if ok else f"\n        {msg or 'assertion failed'}"))
        rows.append(f"\n{len(pub) - bad}/{len(pub)} public cases pass. Check also runs hidden variants of every case.")
        return (1 if bad else 0), "\n".join(rows)

    tasks = [(tid, text, hint, pred_for(i)) for i, (tid, text, hint) in enumerate(task_defs)]
    register_lab(
        slug, tech="security", title=title, ticket=ticket, files=files, readonly=("public_tests.py",) + tuple(extra_readonly), tasks=tasks,
        constraints=[no_collateral], limits=limits + [SANDBOX_NOTE], open_file=open_file, grading=grading,
        commands={"run-tests": (run_public, "run the public attack and legitimate-use cases against your code")},
        toolbar=(("Run public tests", "run-tests"),))
