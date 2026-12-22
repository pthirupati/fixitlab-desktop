"""Every ACTIVE coding lab (python, java, javascript, nodejs, react, html) must be provably solvable
and provably unsolved at the start.

CodeValidateView grades a submission by running the learner's files against visible + hidden tests.
That is only meaningful if, for each lab:

  * the untouched starter FAILS the tests (otherwise the lab is an auto-pass),
  * a known-correct reference solution PASSES every test (otherwise it may be unsolvable),
  * the tests are not tautologies (``assert(true)`` padding can never fail),
  * the lab's title is about what its tests exercise (no generic stub under a specific title),
  * grading finishes within the time limit.

References live outside the shipped YAML (scripts/coding_gen: the hand-authored banks and
``academy_references.py`` / ``html_references.py``), so a learner can never read them from the
scenario. ``scripts/coding_lab_audit.py`` produces the same classification as a table
(docs/technology-scenario-audit.md has the numbers); this module is the standing gate.

Java: there is no JDK in the grading sandbox, so the Java-titled labs are graded as JavaScript and
say so in ``coding_spec.starter_note``; they are held to the same rule.
"""
import importlib.util
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

ROOT = Path(settings.BASE_DIR).parent
TECHS = ("python", "java", "javascript", "nodejs", "react", "html")
JS_TECHS = tuple(t for t in TECHS if t != "python")

# Active coding labs per technology (measured 2026-10-26 after the repair). Retire, never silently lose.
ACTIVE_CODING_FLOORS = {"python": 141, "java": 100, "javascript": 150, "nodejs": 105, "react": 105, "html": 148}
# A lab must grade (starter run + reference run) well inside this wall-clock budget, in seconds.
GRADE_BUDGET_SECONDS = 20.0


def _audit():
    spec = importlib.util.spec_from_file_location("_coding_lab_audit", ROOT / "scripts" / "coding_lab_audit.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rows(techs):
    audit = _audit()
    items = [x for x in audit.active_coding(techs)]
    generic = audit.generic_stub_titles(list(audit.active_coding(audit.TECHS)))

    def one(x):
        t0 = time.monotonic()
        row = audit.classify(x[0], x[1], True, generic)
        row["elapsed"] = time.monotonic() - t0
        return row

    with ThreadPoolExecutor(max_workers=6) as ex:
        return audit, items, list(ex.map(one, items))


class CodingLabIntegrity(SimpleTestCase):
    def _assert_sound(self, techs):
        audit, items, rows = _rows(techs)
        self.assertTrue(rows, "no coding labs found")
        bad = [(r["tech"], r["slug"], r["class"], r["detail"]) for r in rows if r["class"] != "sound"]
        self.assertEqual(
            bad[:15], [],
            f"{len(bad)} active coding labs are not sound (starter must fail, reference must pass, tests real, "
            f"title matches). Fix the lab or retire it (is_active: false + retired_reason).",
        )
        slow = [(r["slug"], round(r["elapsed"], 1)) for r in rows if r["elapsed"] > GRADE_BUDGET_SECONDS]
        self.assertEqual(slow, [], "labs exceeded the grading time budget")

    def test_python_labs_fail_on_starter_and_pass_on_reference(self):
        self._assert_sound(("python",))

    def test_javascript_runtime_labs_fail_on_starter_and_pass_on_reference(self):
        if shutil.which("node") is None:
            self.skipTest("node is not installed here; JS-runtime labs are graded in the node sandbox")
        self._assert_sound(JS_TECHS)

    def test_no_tautology_filler_tests(self):
        audit = _audit()
        offenders = []
        for tech, d, _p in audit.active_coding():
            for t in audit.all_tests(d["coding_spec"]):
                if audit.is_tautology(t["code"]):
                    offenders.append((d["slug"], t["name"]))
        self.assertEqual(offenders[:10], [], f"{len(offenders)} tests that can never fail")

    def test_every_lab_has_a_hidden_test_and_a_visible_test(self):
        audit = _audit()
        thin = [d["slug"] for _t, d, _p in audit.active_coding()
                if not d["coding_spec"].get("hidden_tests") or not d["coding_spec"].get("visible_tests")]
        self.assertEqual(thin, [])

    def test_active_coding_counts_do_not_regress(self):
        audit = _audit()
        counts = {t: 0 for t in TECHS}
        for tech, _d, _p in audit.active_coding():
            counts[tech] += 1
        low = {t: (counts[t], f) for t, f in ACTIVE_CODING_FLOORS.items() if counts[t] < f}
        self.assertEqual(low, {}, "active coding labs fell below the audited floor (actual, floor)")

    def test_java_labs_disclose_that_they_are_graded_as_javascript(self):
        audit = _audit()
        undisclosed = [d["slug"] for _t, d, _p in audit.active_coding(("java",))
                       if d["coding_spec"].get("language") != "java" and not d["coding_spec"].get("starter_note")]
        self.assertEqual(undisclosed[:5], [])

    def test_retired_coding_labs_carry_a_reason(self):
        audit = _audit()
        missing = [d["slug"] for _t, d, _p in audit.load_all()
                   if d.get("coding_spec") and d.get("is_active") is False and not d.get("retired_reason")]
        self.assertEqual(missing[:5], [])

    def test_html_comments_cannot_satisfy_markup_tests(self):
        """PAGE_HTML must be the rendered page: tags hidden in <!-- --> must not pass a 'has <main>' test."""
        from apps.labs.code_exec import grade_submission, compose_user_code_from_files
        if shutil.which("node") is None:
            self.skipTest("node is not installed here")
        audit = _audit()
        d = next(d for _t, d, _p in audit.active_coding(("html",)) if d["slug"] == "academy-html-001-learn-semantic-html")
        spec = d["coding_spec"]
        files = audit.starter_files(spec)
        files["index.html"] = files["index.html"].replace(
            "<!-- TODO: add a landmark region and a top-level heading -->",
            "<!-- <main><h1>Welcome</h1></main> -->",
        )
        res = grade_submission("javascript", compose_user_code_from_files(files, spec["entrypoint"]),
                               audit.all_tests(spec), timeout=8)
        self.assertFalse(res.all_passed, "a commented-out <main> satisfied the markup test")
