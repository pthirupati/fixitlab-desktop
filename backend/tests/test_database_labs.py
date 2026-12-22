"""Real SQL labs for the sqlite, mysql, postgresql and database technologies.

Every lab is graded by the `sql` coding runtime on a real SQLite engine (read-only fixture + the learner's solution.sql on a fresh
in-memory database, then hidden Python tests on rows, constraints, indexes and EXPLAIN QUERY PLAN). The specs live in
scripts/database_specs_*.py; the scenario.yaml files are generated from them by scripts/database_lab_authoring.py.

Proved here: the untouched starter fails; the documented fix passes every test; every named wrong shortcut (deleting data, dropping a
constraint, hard-coding today's answers, ...) fails; no other lab of the same technology is solved by this lab's reference; the written
scenario files equal the specs; the dispatch through the production code-validate endpoint grades correctly and ignores edits to
read-only fixture files; the Run endpoint shows real statement output; the template clones are retired with a reason.
"""
import glob
import importlib
import sys
from pathlib import Path

import yaml
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from apps.labs.code_exec import grade_submission, run_sql_script
from apps.labs.models import LabSession
from apps.question_bank.models import Scenario, Technology

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import database_lab_common as common  # noqa: E402

MODULES = {
    "sqlite": "database_specs_sqlite", "mysql": "database_specs_mysql",
    "postgresql": "database_specs_pg", "database": "database_specs_database",
}
LABS = [lab for mod in MODULES.values() for lab in importlib.import_module(mod).LABS]


def _tests(lab):
    return ([{"name": n, "code": c, "hidden": False} for n, c in lab["visible"]]
            + [{"name": n, "code": c, "hidden": True} for n, c in lab["hidden"]])


def _entry(lab):
    return next(f["content"] for f in lab["files"] if not f.get("readonly"))


def _grade(lab, text):
    return grade_submission("sql", common.compose(lab, text), _tests(lab), timeout=40)


class SpecShapeTests(SimpleTestCase):
    def test_forty_labs_ten_per_technology_with_unique_slugs(self):
        self.assertEqual(len(LABS), 40)
        self.assertEqual(len({lab["slug"] for lab in LABS}), 40)
        for tech in MODULES:
            self.assertEqual(sum(1 for lab in LABS if lab["tech"] == tech), 10, tech)

    def test_every_lab_has_enough_content(self):
        for lab in LABS:
            with self.subTest(lab["slug"]):
                self.assertGreaterEqual(len(lab["visible"]), 2)
                self.assertGreaterEqual(len(lab["hidden"]), 4)
                self.assertEqual(len(lab["hints"]), 5)
                self.assertGreaterEqual(len(lab["learn"]), 3)
                self.assertGreaterEqual(len(lab["shortcuts"]), 1, "every lab names at least one wrong shortcut")
                self.assertTrue(lab["limits"] and lab["engine"])
                names = [n for n, _ in lab["visible"] + lab["hidden"]]
                self.assertEqual(len(names), len(set(names)), "duplicate test names")

    def test_tests_are_not_string_matches_on_the_learners_sql(self):
        for lab in LABS:
            for name, code in lab["visible"] + lab["hidden"]:
                self.assertNotIn("user_sql", code, (lab["slug"], name))
                self.assertNotIn("USER_SRC", code, (lab["slug"], name))

    def test_modelled_labs_say_so_and_sqlite_stand_in_is_documented(self):
        for lab in LABS:
            text = lab["engine"].lower()
            if lab["tech"] in ("mysql", "postgresql", "database"):
                self.assertTrue("not a " in text or "stand-in" in text, lab["slug"])
            else:
                self.assertIn("real sqlite", text)


class LabBehaviourTests(SimpleTestCase):
    maxDiff = None

    def test_every_untouched_starter_fails_and_every_reference_passes(self):
        problems = []
        for lab in LABS:
            ref = _grade(lab, lab["solution"])
            if not ref.all_passed:
                problems.append(f"{lab['slug']}: reference fails {[(o.name, o.message[:80]) for o in ref.outcomes if not o.passed] or ref.error}")
            start = _grade(lab, _entry(lab))
            if start.all_passed:
                problems.append(f"{lab['slug']}: STARTER ALREADY PASSES")
        self.assertEqual(problems, [], "\n" + "\n".join(problems))

    def test_every_named_wrong_shortcut_fails(self):
        problems = []
        for lab in LABS:
            for name, text in lab["shortcuts"]:
                if _grade(lab, text).all_passed:
                    problems.append(f"{lab['slug']}: shortcut '{name}' passes")
        self.assertEqual(problems, [], "\n" + "\n".join(problems))

    def test_no_other_labs_reference_solves_a_lab_of_the_same_technology(self):
        problems = []
        for tech in MODULES:
            group = [lab for lab in LABS if lab["tech"] == tech]
            for lab in group:
                for other in group:
                    if other is lab:
                        continue
                    if _grade(lab, other["solution"]).all_passed:
                        problems.append(f"{other['slug']}'s fix passes {lab['slug']}")
        self.assertEqual(problems, [], "\n" + "\n".join(problems))

    def test_hidden_tests_run_against_data_the_learner_cannot_see(self):
        """A learner who edits only the visible tests' worth of behaviour cannot pass: hidden tests insert their own rows/
        statistics. Spot-check one lab per technology: a hard-coded answer for today's data passes the visible tests but not all."""
        hard_coded = {
            "sq-null-semantics-report-views": "sq-null-semantics-report-views",
            "my-slow-log-index-candidates": "my-slow-log-index-candidates",
            "pgx-autovacuum-trigger-math": "pgx-autovacuum-trigger-math",
            "dbx-gaps-and-islands": "dbx-gaps-and-islands",
        }
        by_slug = {lab["slug"]: lab for lab in LABS}
        for slug in hard_coded:
            lab = by_slug[slug]
            names = {n for n, _ in lab["shortcuts"]}
            self.assertTrue(names, slug)
            for name, text in lab["shortcuts"]:
                res = _grade(lab, text)
                visible_passed = [o for o in res.outcomes if not o.hidden and o.passed]
                hidden_failed = [o for o in res.outcomes if o.hidden and not o.passed]
                if "hard-coded" in name:
                    self.assertTrue(visible_passed and hidden_failed, (slug, name))


class ScenarioFileTests(SimpleTestCase):
    def test_written_scenarios_equal_the_specs(self):
        problems = []
        for lab in LABS:
            f = ROOT / "scenarios" / lab["tech"] / lab["slug"] / "scenario.yaml"
            if not f.is_file():
                problems.append(f"{lab['slug']}: scenario.yaml missing (run scripts/database_lab_authoring.py)")
                continue
            data = yaml.safe_load(f.read_text(encoding="utf-8"))
            spec = data["coding_spec"]
            if data.get("is_active") is False:
                problems.append(f"{lab['slug']}: inactive")
            if not data.get("coding_mode") or spec.get("language") != "sql":
                problems.append(f"{lab['slug']}: not a sql coding lab")
            if [t["code"] for t in spec["visible_tests"] + spec["hidden_tests"]] != [c for _, c in lab["visible"] + lab["hidden"]]:
                problems.append(f"{lab['slug']}: tests differ from the spec")
            if [(x["path"], x["content"], x["readonly"]) for x in spec["files"]] != [(x["path"], x["content"], bool(x.get("readonly"))) for x in lab["files"]]:
                problems.append(f"{lab['slug']}: files differ from the spec")
            if "systemctl" in f.read_text(encoding="utf-8"):
                problems.append(f"{lab['slug']}: still mentions systemctl")
            if not (data.get("limitations") and "LIMITATIONS:" in data["description"]):
                problems.append(f"{lab['slug']}: no honest limitations")
        self.assertEqual(problems, [], "\n" + "\n".join(problems))

    def test_every_graded_lab_in_the_scenario_files_is_solved_by_its_documented_solution(self):
        """Grade straight from the YAML as the server would: composed files + hidden/visible tests from the file."""
        by_slug = {lab["slug"]: lab for lab in LABS}
        for slug, lab in by_slug.items():
            data = yaml.safe_load((ROOT / "scenarios" / lab["tech"] / slug / "scenario.yaml").read_text(encoding="utf-8"))
            spec = data["coding_spec"]
            tests = ([{**t, "hidden": False} for t in spec["visible_tests"]] + [{**t, "hidden": True} for t in spec["hidden_tests"]])
            ro = [f["content"] for f in spec["files"] if f.get("readonly")]
            self.assertTrue(grade_submission("sql", "\n\n".join(ro + [lab["solution"]]), tests, timeout=40).all_passed, slug)

    def test_clones_are_retired_with_a_reason_and_real_labs_are_active(self):
        for tech in ("mysql", "postgresql", "database"):
            for f in glob.glob(str(ROOT / "scenarios" / tech / "academy-*" / "scenario.yaml")):
                d = yaml.safe_load(Path(f).read_text(encoding="utf-8"))
                if d.get("simulation_type") == "database" and not d.get("coding_mode"):
                    self.assertIs(d.get("is_active"), False, d["slug"])
                    self.assertIn("systemctl is-active", d.get("retired_reason", ""), d["slug"])
        for tech in ("mysql", "postgresql", "sqlite"):
            for f in glob.glob(str(ROOT / "scenarios" / tech / f"{tech}-lab-*" / "scenario.yaml")):
                d = yaml.safe_load(Path(f).read_text(encoding="utf-8"))
                self.assertIs(d.get("is_active"), False, d["slug"])
                self.assertIn("NotImplementedError", d.get("retired_reason", ""), d["slug"])

    def test_the_hundred_real_sqlite_academy_labs_are_untouched(self):
        files = glob.glob(str(ROOT / "scenarios" / "sqlite" / "academy-sqlite-*" / "scenario.yaml"))
        active = [f for f in files if yaml.safe_load(Path(f).read_text(encoding="utf-8")).get("is_active") is not False
                  and yaml.safe_load(Path(f).read_text(encoding="utf-8")).get("simulation_type") == "database"]
        self.assertEqual(len(active), 100)


class RunSqlTests(SimpleTestCase):
    def test_run_applies_the_setup_silently_and_reports_a_broken_setup(self):
        r = run_sql_script("SELECT COUNT(*) AS n FROM t;", setup="CREATE TABLE t(a); INSERT INTO t VALUES (1),(2);")
        self.assertEqual([s["rows"] for s in r["statements"]], [[[2]]])
        bad = run_sql_script("SELECT 1;", setup="CREATE TABLE;")
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["statements"][0]["sql"], "(lab fixture)")

    def test_run_returns_rows_and_plan_output(self):
        r = run_sql_script("CREATE TABLE t(a INTEGER, b TEXT); INSERT INTO t VALUES (1,'x'),(2,NULL);\n"
                           "SELECT a, b FROM t ORDER BY a;\nEXPLAIN QUERY PLAN SELECT * FROM t WHERE a = 1;\n")
        self.assertTrue(r["ok"], r)
        sel = [s for s in r["statements"] if "columns" in s]
        self.assertEqual(sel[0]["rows"], [[1, "x"], [2, None]])
        self.assertIn("SCAN", str(sel[1]["rows"]))

    def test_run_stops_at_the_first_error_and_reports_it(self):
        r = run_sql_script("SELECT 1;\nSELECT * FROM nope;\nSELECT 2;")
        self.assertFalse(r["ok"])
        self.assertEqual(len(r["statements"]), 2)
        self.assertIn("no such table", r["statements"][1]["error"])

    def test_run_matches_grading_semantics_for_vacuum_and_labels_statements_by_their_code(self):
        r = run_sql_script("CREATE TABLE t(a);\n-- purge\nINSERT INTO t VALUES (1);\nDELETE FROM t;\nVACUUM;\nPRAGMA freelist_count;")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["statements"][-1]["rows"], [[0]])
        self.assertEqual(r["statements"][1]["sql"], "INSERT INTO t VALUES (1);")

    def test_run_cannot_attach_a_file(self):
        r = run_sql_script("ATTACH DATABASE '/tmp/should_not_exist_fixitlab.db' AS x;")
        self.assertFalse(r["ok"], r)
        self.assertFalse(Path("/tmp/should_not_exist_fixitlab.db").exists())

    def test_run_limits_rows_and_handles_empty_script(self):
        r = run_sql_script("WITH RECURSIVE s(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM s WHERE n < 500) SELECT n FROM s;")
        st = r["statements"][0]
        self.assertEqual(len(st["rows"]), 60)
        self.assertTrue(st["truncated"])
        self.assertFalse(run_sql_script("   ")["ok"])


class ProductionEndpointTests(TestCase):
    """Grade and Run through the real views: the dispatch the learner's browser uses."""

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username="dbl", email="dbl@test.com", password="Pass123!")
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.tech = Technology.objects.create(name="Database", slug="database", description="d", price=0, is_active=True)

    def _session(self, lab):
        data = yaml.safe_load((ROOT / "scenarios" / lab["tech"] / lab["slug"] / "scenario.yaml").read_text(encoding="utf-8"))
        sc = Scenario.objects.filter(slug=lab["slug"]).first() or Scenario.objects.create(
            title=data["title"], description="d", technology=self.tech, slug=lab["slug"], category="Fix", difficulty="easy",
            is_free=True, is_active=True, lab_mode="simulation", simulation_type="database", coding_mode=True,
            coding_spec=data["coding_spec"], time_limit=1200, max_score=100)
        return LabSession.objects.create(user=self.user, scenario=sc, status="RUNNING", provider="simulation", duration_limit=1200), data

    def _files(self, data, solution_text):
        entry = data["coding_spec"]["entrypoint"]
        files = {f["path"]: f["content"] for f in data["coding_spec"]["files"]}
        files[entry] = solution_text
        return files, entry

    def test_untouched_starter_fails_then_documented_fix_passes_through_code_validate(self):
        lab = next(x for x in LABS if x["slug"] == "sq-lost-update-version-guard")
        s, data = self._session(lab)
        files, entry = self._files(data, _entry(lab))
        r = self.client.post(f"/api/labs/{s.id}/code-validate/", {"language": "sql", "files": files, "entrypoint": entry}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.data["passed"])
        s.refresh_from_db()
        self.assertEqual(s.status, "RUNNING")
        files, entry = self._files(data, lab["solution"])
        r = self.client.post(f"/api/labs/{s.id}/code-validate/", {"language": "sql", "files": files, "entrypoint": entry}, format="json")
        self.assertTrue(r.data["passed"], r.data)
        self.assertTrue(all(t["passed"] for t in r.data["tests"]))

    def test_a_learner_cannot_edit_the_read_only_fixture_to_pass(self):
        lab = next(x for x in LABS if x["slug"] == "my-slow-log-index-candidates")
        s, data = self._session(lab)
        files, entry = self._files(data, lab["solution"])
        # sabotage the data the learner is supposed to analyse: the server must substitute the scenario's own fixture file
        files["schema.sql"] = "CREATE TABLE slow_log(id INTEGER PRIMARY KEY, digest TEXT, user TEXT, query_ms INT, lock_ms INT, rows_sent INT, rows_examined INT);"
        r = self.client.post(f"/api/labs/{s.id}/code-validate/", {"language": "sql", "files": files, "entrypoint": entry}, format="json")
        self.assertTrue(r.data["passed"], r.data)   # the real fixture was used, so the correct fix still passes
        files[entry] = "CREATE VIEW index_candidates AS SELECT 'x' AS digest, 1 AS calls, 1 AS total_ms, 1 AS avg_ms, 1 AS examined_per_sent;\nCREATE VIEW lock_bound AS SELECT 'y' AS digest, 1.0 AS lock_share;\n"
        files["schema.sql"] = "-- emptied\n"
        s, _ = self._session(lab)   # the first session was completed by the correct fix
        r = self.client.post(f"/api/labs/{s.id}/code-validate/", {"language": "sql", "files": files, "entrypoint": entry}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.data.get("passed"), r.data)

    def test_run_endpoint_shows_real_output_and_never_completes_the_session(self):
        lab = next(x for x in LABS if x["slug"] == "sq-index-filter-and-sort")
        s, data = self._session(lab)
        files, entry = self._files(data, "SELECT COUNT(*) AS n FROM orders;\nEXPLAIN QUERY PLAN SELECT id FROM orders WHERE customer_id = 42 AND status = 'open' ORDER BY created_at DESC LIMIT 10;\n")
        r = self.client.post(f"/api/labs/{s.id}/code-run/", {"language": "sql", "files": files, "entrypoint": entry}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.data["ok"], r.data)
        self.assertEqual([st["n"] for st in r.data["statements"]], [1, 2], "the read-only fixture is applied silently")
        counts = [st for st in r.data["statements"] if st.get("columns") == ["n"]]
        self.assertEqual(counts[0]["rows"], [[40000]])
        self.assertIn("TEMP B-TREE", str(r.data["statements"][-1]["rows"]))
        s.refresh_from_db()
        self.assertEqual(s.status, "RUNNING")
        self.assertFalse(s.validation_passed)

    def test_run_is_refused_for_non_sql_labs_and_other_users(self):
        lab = next(x for x in LABS if x["slug"] == "sq-index-filter-and-sort")
        s, data = self._session(lab)
        s.scenario.coding_spec = {**s.scenario.coding_spec, "language": "python"}
        s.scenario.save()
        r = self.client.post(f"/api/labs/{s.id}/code-run/", {"code": "SELECT 1"}, format="json")
        self.assertEqual(r.status_code, 400)
        other = APIClient()
        other.force_authenticate(user=get_user_model().objects.create_user(username="o", email="o@test.com", password="Pass123!"))
        self.assertEqual(other.post(f"/api/labs/{s.id}/code-run/", {"code": "SELECT 1"}, format="json").status_code, 404)
