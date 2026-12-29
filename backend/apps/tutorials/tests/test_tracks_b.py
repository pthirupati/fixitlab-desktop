"""Track lessons: every documented command succeeds on the lesson machine, in order, and every level is covered."""

from django.test import TestCase, override_settings

from apps.labs.provisioner.simulation.py_labs import can_run_python
from apps.tutorials import lesson_runtime as runtime
from apps.tutorials.lessons import LESSONS, tracks_b
from apps.tutorials.lessons.base import RUN, TASK

LEVELS = ("beginner", "intermediate", "advanced", "production")
TRACKS = ("Databases", "MySQL", "PostgreSQL", "SQLite", "Data science", "Prometheus", "Grafana", "OpenTelemetry", "Service mesh",
          "Ansible", "DevOps", "DevSecOps", "GitOps", "Git",
          "Python", "Java", "JavaScript", "Node.js", "React", "HTML", "Prompt engineering",
          "Security", "Cybersecurity", "SOC", "Forward deployed engineering", "PeopleSoft")


@override_settings(LEARNER_CODE_SANDBOX=True, LEARNER_CODE_WASM=True)
class TrackLessonTests(TestCase):
    def test_every_track_has_every_level(self):
        for tech in TRACKS:
            with self.subTest(tech=tech):
                levels = {lesson.level for lesson in LESSONS if lesson.tech == tech}
                self.assertEqual([x for x in LEVELS if x not in levels], [])

    def test_every_documented_command_succeeds(self):
        for lesson in tracks_b.LESSONS:
            env = runtime.LessonEnv(lesson)
            for step in lesson.steps:
                if step.kind not in (RUN, TASK):
                    continue
                with self.subTest(lesson=lesson.slug, step=step.id):
                    if step.kind == TASK:
                        self.assertFalse(runtime.check_step(env, step)[0], "passes before the work is done")
                    for command in step.commands:
                        if command.startswith("python3 ") and not can_run_python():
                            self.skipTest("no sandbox to run Python in")
                        output, code = env.run(command)
                        allowed = step.ok_codes if step.kind == RUN else (0,)
                        self.assertIn(code, allowed, f"{command}\n{output}")
                    done, detail = runtime.check_step(env, step)
                    self.assertTrue(done, detail)
