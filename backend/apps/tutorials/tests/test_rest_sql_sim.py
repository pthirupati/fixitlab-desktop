"""ROLLBACK TO a savepoint undoes only what came after it."""
from django.test import SimpleTestCase

from apps.tutorials import lesson_runtime as runtime
from apps.tutorials.lessons import LESSONS


class SavepointTests(SimpleTestCase):
    def test_work_before_the_savepoint_survives(self):
        for console, command in (("PostgreSQL", 'psql -c "{}"'), ("MySQL", 'mysql -e "{}"')):
            with self.subTest(dialect=console):
                lesson = next(one for one in LESSONS if one.tech == console and one.consoles)
                env = runtime.LessonEnv(lesson)
                sql = ("CREATE TABLE sp_t (n int); BEGIN; INSERT INTO sp_t VALUES (1); SAVEPOINT a; "
                       "INSERT INTO sp_t VALUES (2); ROLLBACK TO SAVEPOINT a; COMMIT; SELECT count(*) AS kept FROM sp_t;")
                output, code = env.run(command.format(sql))
                self.assertEqual(code, 0, output)
                self.assertRegex(output, r"(?m)^\s*1\s*$")
