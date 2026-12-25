"""Learner SQL must stay inside its database on every OS: it runs where no OS sandbox exists (Windows, Linux)."""
import os
import sqlite3
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, override_settings

from apps.labs import code_exec, playground_engine
from apps.vmware_sim.datascience_v2_facades import _run_sql_sqlite
from apps.labs import prompt_tasks
from common import learner_sandbox, sql_guard


@override_settings(LEARNER_CODE_SANDBOX=True, SANDBOX_DOCKER=False)
class _NoOsSandbox(SimpleTestCase):
    def setUp(self):
        patcher = mock.patch.object(learner_sandbox, "available", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.secret = self.dir / "secret.db"
        con = sqlite3.connect(self.secret)
        con.executescript("CREATE TABLE s (v TEXT); INSERT INTO s VALUES ('tok-9d2f');")
        con.close()
        self.before = self.secret.read_bytes()

    def escapes(self):
        """SQL that tries to read the secret, write a file, load code or lift a limit."""
        out, secret = (self.dir / "out.db").as_posix(), self.secret.as_posix()
        half = len(out) // 2
        return [
            f"ATTACH DATABASE '{secret}' AS x; SELECT v FROM x.s;",
            f"ATTACH '{out}' AS x; CREATE TABLE x.t (v);",
            f"ATTACH '{out[:half]}' || '{out[half:]}' AS x; CREATE TABLE x.t (v);",
            f"ATTACH 'file:{out}?mode=rwc' AS x; CREATE TABLE x.t (v);",
            f"CREATE TABLE t (v); VACUUM INTO '{out}';",
            f"CREATE TABLE t (v); VACUUM main INTO '{out[:half]}' || '{out[half:]}';",
            "SELECT load_extension('/tmp/evil');",
            f"PRAGMA temp_store_directory = '{self.dir.as_posix()}';",
            f"PRAGMA data_store_directory = '{self.dir.as_posix()}';",
            "PRAGMA hard_heap_limit = 9000000000;",
            "PRAGMA temp_store = 1;",
            "PRAGMA writable_schema = ON;",
            "PRAGMA max_page_count = 4000000000;",
            "SELECT * FROM pragma_table_info('s'); SELECT fts3_tokenizer('simple');",
            f"CREATE VIRTUAL TABLE v USING csv(filename='{secret}');",
        ]

    def assertContained(self, shown, sql):
        self.assertNotIn("tok-9d2f", shown, sql)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["secret.db"], sql)
        self.assertEqual(self.secret.read_bytes(), self.before, sql)


class RunAndGradeTests(_NoOsSandbox):
    def test_every_escape_is_refused_by_run(self):
        for sql in self.escapes():
            with self.subTest(sql):
                res = code_exec.run_sql_script(sql)
                self.assertFalse(res["ok"], res)
                self.assertContained(str(res), sql)

    def test_dialect_labs_are_confined_too(self):
        secret, out = self.secret.as_posix(), (self.dir / "out.txt").as_posix()
        for dialect, extra in (("mysql", [f"SELECT 'x' INTO OUTFILE '{out}';", f"LOAD DATA INFILE '{secret}' INTO TABLE t;",
                                          f"\\! cat {secret}", f"system cp {secret} {out}"]),
                               ("postgresql", [f"COPY (SELECT 1) TO '{out}';", f"COPY t FROM '{secret}';",
                                               f"SELECT pg_read_file('{secret}');", f"\\! cat {secret}"])):
            for sql in self.escapes() + extra:
                with self.subTest(f"{dialect}: {sql}"):
                    res = code_exec.run_sql_script(sql, dialect=dialect)
                    self.assertContained(str(res), sql)

    def test_the_learners_script_is_confined_while_grading(self):
        for sql in self.escapes():
            with self.subTest(sql):
                res = code_exec.grade_submission("sql", sql, [{"name": "t", "code": "assert True"}])
                self.assertFalse(res.all_passed)
                self.assertContained(str(res), sql)

    def test_ordinary_sql_runs_and_is_graded(self):
        sql = ("ATTACH ':memory:' AS backup; CREATE TABLE t (v INTEGER); INSERT INTO t VALUES (6), (7);"
               "CREATE TABLE backup.t AS SELECT * FROM t; VACUUM; CREATE VIRTUAL TABLE f USING fts5(body);"
               "PRAGMA foreign_keys = ON; CREATE INDEX i ON t (v);")
        res = code_exec.grade_submission("sql", sql, [{"name": "t", "code": "assert scalar('SELECT SUM(v) FROM backup.t') == 13"}])
        self.assertTrue(res.all_passed, res)
        run = code_exec.run_sql_script("SELECT 6 * 7 AS a")
        self.assertEqual((run["ok"], run["statements"][0]["rows"]), (True, [[42]]), run)

    def test_sql_still_runs_when_the_user_already_has_many_threads(self):
        # Linux counts threads against the per-user process limit, which broke the SQL child on a busy desktop.
        stop = threading.Event()
        threads = [threading.Thread(target=stop.wait) for _ in range(80)]
        for thread in threads:
            thread.start()
        try:
            res = code_exec.run_sql_script("SELECT 1")
        finally:
            stop.set()
            for thread in threads:
                thread.join()
        self.assertTrue(res["ok"], res)

    def test_runaway_queries_are_stopped(self):
        started = time.monotonic()
        res = code_exec.run_sql_script(
            "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c) SELECT count(*) FROM c;", timeout=2)
        self.assertFalse(res["ok"], res)
        self.assertLess(time.monotonic() - started, 20)

    def test_memory_is_limited(self):
        grow = ("CREATE TABLE t (b BLOB); WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c LIMIT 2000) "
                "INSERT INTO t SELECT randomblob(1000000) FROM c;")
        for sql, dialect in ((grow, None), ("SELECT length(randomblob(900000000));", None),
                             ("SELECT length(repeat('x', 3000000000));", "mysql"),
                             ("SELECT length(lpad('x', 3000000000, 'y'));", "postgresql")):
            with self.subTest(sql):
                self.assertFalse(code_exec.run_sql_script(sql, timeout=30, dialect=dialect)["ok"])

    def test_learner_programs_are_still_refused(self):
        marker = self.dir / "ran"
        code = f"open({str(marker)!r}, 'w').write('x')"
        for language in ("python", "javascript"):
            result = code_exec.grade_submission(language, code, [{"name": "t", "code": "assert True"}])
            self.assertFalse(result.all_passed)
        self.assertFalse(marker.exists())


class PlaygroundTests(_NoOsSandbox):
    def setUp(self):
        super().setUp()
        self.definition = playground_engine.get_definition("sql")
        self.session = f"guard-{id(self)}"
        self.addCleanup(playground_engine.reset, self.session)

    def run_sql(self, sql):
        return playground_engine.run_sql(self.session, self.definition, sql)

    def test_every_escape_is_refused(self):
        for sql in self.escapes():
            with self.subTest(sql):
                playground_engine.reset(self.session)
                res = self.run_sql(sql)
                self.assertFalse(res["ok"], res)
                self.assertContained(str(res), sql)

    def test_ordinary_sql_still_works(self):
        res = self.run_sql("SELECT COUNT(*) FROM employees; VACUUM; SELECT name FROM employees WHERE id = 1;")
        self.assertEqual((res["ok"], res["rows"]), (True, [["Asha"]]), res)

    def test_time_and_memory_are_limited(self):
        endless = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c) SELECT count(*) FROM c"
        with mock.patch.object(playground_engine, "SQL_STATEMENT_SECONDS", 1.0):
            started = time.monotonic()
            res = self.run_sql(endless)
            self.assertIn("interrupted", res["error"])
            # A view the learner leaves behind runs during REST calls and is stopped the same way.
            self.assertTrue(self.run_sql(f"DROP TABLE orders; DROP TABLE products; CREATE VIEW products AS "
                                         f"SELECT * FROM ({endless})")["ok"])
            status, body = playground_engine.rest_http_api(self.session, "GET", "/api/products")
            self.assertEqual(status, 400, body)
            self.assertLess(time.monotonic() - started, 20)
        self.assertFalse(self.run_sql("SELECT length(randomblob(50000000))")["ok"])
        full = self.run_sql("CREATE TABLE big (b); WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c LIMIT 200) "
                            "INSERT INTO big SELECT randomblob(1000000) FROM c")
        self.assertIn("full", full["error"])


class DatasetCellTests(_NoOsSandbox):
    def test_every_escape_is_refused(self):
        for script in self.escapes():
            for sql in filter(None, (s.strip() for s in script.split(";"))):
                with self.subTest(sql):
                    try:
                        shown = str(_run_sql_sqlite(sql, ["a"], [{"a": 1}]))
                    except (sqlite3.Error, sqlite3.Warning, MemoryError) as exc:
                        shown = str(exc)
                    self.assertContained(shown, sql)

    def test_queries_work(self):
        self.assertEqual(_run_sql_sqlite("SELECT SUM(a) AS s FROM t", ["a"], [{"a": 1}, {"a": 2}])[0], [{"s": 3}])


class GuardTests(SimpleTestCase):
    def test_an_added_authorizer_cannot_loosen_the_guard(self):
        con = sqlite3.connect(":memory:", factory=sql_guard.GuardedConnection)
        for inner in (lambda *a: sqlite3.SQLITE_OK, None):
            con.set_authorizer(inner)
            with self.assertRaises(sqlite3.DatabaseError):
                con.execute(f"ATTACH '{os.devnull}-x' AS x")
        con.close()


class PlaygroundStorageTests(SimpleTestCase):
    """Everything a playground session stores stays under its page cap, in memory."""

    def _connection(self):
        con = sql_guard.confine(sqlite3.connect(":memory:"))
        self.addCleanup(con.close)
        return con

    def test_no_database_can_be_attached_but_vacuum_works(self):
        con = self._connection()
        for statement in ("ATTACH '' AS scratch", "ATTACH ':memory:' AS scratch"):
            with self.assertRaises(sqlite3.DatabaseError):
                con.execute(statement)
        con.execute("CREATE TABLE t (v)")
        con.commit()
        sql_guard.vacuum(con.cursor(), "VACUUM")
        with self.assertRaises(sqlite3.DatabaseError):  # the allowance ends with the VACUUM
            con.execute("ATTACH '' AS scratch")

    def test_tables_cannot_grow_past_the_cap(self):
        con = self._connection()
        con.execute("CREATE TEMP TABLE t (v)")
        with self.assertRaises((sqlite3.DatabaseError, MemoryError)):
            for _ in range(100):
                con.execute("INSERT INTO t VALUES (zeroblob(1000000))")


class TemplateTaskTests(SimpleTestCase):
    task = {"type": "template", "cases": [{"name": "one", "data": {"items": ["a", "b"], "word": "x" * 20},
                                           "lines": ["2: a, b"]}]}

    def _render(self, template):
        return dict(prompt_tasks.check_task(template, self.task))

    def test_ordinary_templates_render(self):
        out = self._render("{{ items | length }}: {% for i in items %}{{ i }}{% if not loop.last %}, {% endif %}{% endfor %}")
        self.assertTrue(all(out.values()), out)

    def test_mappings_can_be_looped_over(self):
        task = {"type": "template", "cases": [{"name": "one", "data": {"terms": {"a": "1"}}, "lines": ["a: 1"]}]}
        out = prompt_tasks.check_task("{% for k, v in terms.items() %}{{ k }}: {{ v }}{% endfor %}", task)
        self.assertTrue(all(ok for _, ok in out), out)

    def test_templates_that_could_exhaust_memory_are_refused(self):
        for template in ('{{ word | center(300000000) }}', '{{ word.ljust(300000000) }}', '{% set a = word ~ word %}',
                         '{{ word * 9 }}', '{{ word + word }}', '{{ word | replace("x", "xxxx") }}',
                         '{{ word | join(word | join(word)) }}', '{% for a in "aaaa" %}{% endfor %}'):
            label = next(iter(self._render(template)))
            self.assertIn("(", label, template)
            self.assertFalse(self._render(template)[label], template)
