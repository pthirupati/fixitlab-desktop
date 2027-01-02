"""Interactive lessons: every step is solvable, none passes untouched, and only the server decides."""

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.labs.provisioner.simulation.py_labs import can_run_python
from apps.tutorials import lesson_runtime as runtime
from apps.tutorials.lessons import LESSONS, get_lesson
from apps.tutorials.lessons.base import QUIZ, RUN, TASK
from apps.tutorials.models import LessonEnvironment, LessonStepProgress

_BROKEN_OUTPUT = ("command not found", "not modelled", "not supported", "not available", "invalid option",
                  "unrecognized", "unknown command", "could not run that command", "no full-screen editor")


class LessonContentTests(TestCase):
    def test_lessons_are_complete(self):
        self.assertEqual(len({lesson.slug for lesson in LESSONS}), len(LESSONS))
        for lesson in LESSONS:
            with self.subTest(lesson=lesson.slug):
                self.assertLessEqual(len(lesson.slug), 80)
                self.assertIn(lesson.level, {"beginner", "intermediate", "advanced", "production"})
                for text in (lesson.title, lesson.summary, lesson.simple, lesson.analogy, lesson.why, lesson.diagram,
                             lesson.real_world):
                    self.assertTrue(text.strip())
                self.assertTrue(lesson.words and lesson.parts and lesson.failures)
                self.assertEqual(len({s.id for s in lesson.steps}), len(lesson.steps))
                self.assertGreaterEqual(sum(s.kind in (RUN, TASK) for s in lesson.steps), 3)
                for step in lesson.steps:
                    self.assertLessEqual(len(step.id), 40)
                    if step.kind == RUN:
                        self.assertEqual(len(step.commands), len(step.expect), step.id)
                    elif step.kind == TASK:
                        self.assertTrue(step.commands and step.hints and step.check, step.id)
                    elif step.kind == QUIZ:
                        self.assertTrue(0 <= step.answer < len(step.options), step.id)
                        self.assertTrue(step.explanation, step.id)

    def test_an_untouched_machine_passes_nothing(self):
        for lesson in LESSONS:
            env = runtime.LessonEnv(lesson)
            for step in lesson.steps:
                if step.kind in (RUN, TASK):
                    with self.subTest(lesson=lesson.slug, step=step.id):
                        self.assertFalse(runtime.check_step(env, step)[0])

    def test_a_failed_check_says_whether_the_command_ran_and_what_to_do(self):
        lesson = next(item for item in LESSONS if any(s.kind == RUN for s in item.steps))
        step = next(s for s in lesson.steps if s.kind == RUN)
        env = runtime.LessonEnv(lesson)
        detail = runtime.check_step(env, step)[1]
        self.assertIn(f"Not run yet: {step.commands[0]}", detail)
        self.assertIn("Next:", detail)
        env.history.append({"cmd": step.commands[0], "code": 99})
        detail = runtime.check_step(env, step)[1]
        self.assertIn(f"Ran, but failed (exit status 99): {step.commands[0]}", detail)
        self.assertIn("Next:", detail)

    def test_the_documented_commands_pass_every_step_in_order(self):
        for lesson in LESSONS:
            env = runtime.LessonEnv(lesson)
            for step in lesson.steps:
                if step.kind not in (RUN, TASK):
                    continue
                if any(c.startswith("python3 ") for c in step.commands) and not can_run_python():
                    continue  # this machine has no sandbox for learner code; test_tracks_b runs these where it has
                outputs = [(command, *env.run(command)) for command in step.commands]
                with self.subTest(lesson=lesson.slug, step=step.id):
                    for command, output, _code in outputs:
                        for broken in _BROKEN_OUTPUT:
                            self.assertNotIn(broken, output, command)
                    done, detail = runtime.check_step(env, step)
                    self.assertTrue(done, f"{detail} :: {outputs}")


class LessonApiTests(TestCase):
    def setUp(self):
        cache.clear()
        runtime._slots.clear()
        self.user = get_user_model().objects.create_user(username="learner", password="pass-word-123",
                                                        email="learner@example.com")
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.base = "/api/tutorials/lessons/linux-permissions/"

    def post(self, path, data=None):
        return self.client.post(self.base + path, data or {}, format="json")

    def check(self, step_id):
        res = self.post("check/", {"step_id": step_id})
        self.assertEqual(res.status_code, 200, res.content)
        return res.data

    def test_signed_out_requests_are_refused(self):
        anonymous = APIClient()
        self.assertIn(anonymous.get("/api/tutorials/lessons/").status_code, (401, 403))
        self.assertIn(anonymous.post(self.base + "run/", {"command": "id"}, format="json").status_code, (401, 403))

    def test_list_and_detail_hide_answers_and_solutions(self):
        listed = self.client.get("/api/tutorials/lessons/").data["lessons"]
        self.assertEqual(len(listed), len(LESSONS))
        data = self.client.get(self.base).data
        steps = {s["id"]: s for s in data["steps"]}
        self.assertNotIn("answer", steps["check"])
        self.assertNotIn("explanation", steps["check"])
        self.assertNotIn("outputs", steps["exec"])
        self.assertNotIn("commands", steps["exec"])
        self.assertTrue(steps["list"]["outputs"][0]["output"])
        self.assertEqual(self.client.get("/api/tutorials/lessons/nope/").status_code, 404)

    def test_a_task_passes_only_after_the_work_is_done(self):
        self.assertFalse(self.check("exec")["passed"])
        self.assertFalse(LessonStepProgress.objects.exists())
        res = self.post("run/", {"command": "chmod 750 /opt/deploy/deploy.sh"})
        self.assertEqual((res.status_code, res.data["exit_code"]), (200, 0))
        result = self.check("exec")
        self.assertTrue(result["passed"])
        self.assertIn("outputs", result["step"])
        self.assertEqual(result["passed_steps"], ["exec"])
        self.assertFalse(result["completed"])

    def test_the_machine_is_rebuilt_from_the_stored_commands(self):
        self.post("run/", {"command": "chmod 750 /opt/deploy/deploy.sh"})
        runtime._slots.clear()  # another worker process, or a restart
        self.assertTrue(self.check("exec")["passed"])

    def test_reset_starts_a_fresh_machine_and_keeps_passed_steps(self):
        self.post("run/", {"command": "chmod 750 /opt/deploy/deploy.sh"})
        self.check("exec")
        self.assertEqual(self.post("reset/").status_code, 200)
        self.assertEqual(LessonEnvironment.objects.get().commands, [])
        self.assertFalse(self.check("exec")["passed"])
        self.assertEqual(self.client.get(self.base).data["passed_steps"], ["exec"])

    def test_quiz_is_graded_on_the_server(self):
        step = next(s for s in get_lesson("linux-permissions").steps if s.kind == QUIZ)
        wrong = self.post("quiz/", {"step_id": step.id, "choice": (step.answer + 1) % len(step.options)}).data
        self.assertFalse(wrong["passed"])
        self.assertNotIn("answer", wrong)
        right = self.post("quiz/", {"step_id": step.id, "choice": step.answer}).data
        self.assertTrue(right["passed"])
        self.assertEqual(right["answer"], step.answer)
        self.assertEqual(LessonStepProgress.objects.get().step_id, step.id)

    def test_bad_requests(self):
        self.assertEqual(self.post("run/", {"command": ["id"]}).status_code, 400)
        self.assertEqual(self.post("run/", {"command": "x" * (runtime.MAX_COMMAND_LEN + 1)}).status_code, 400)
        self.assertEqual(self.post("check/", {"step_id": "check"}).status_code, 400)
        self.assertEqual(self.post("quiz/", {"step_id": "exec", "choice": 0}).status_code, 400)

    def test_reboot_is_answered_not_run(self):
        res = self.post("run/", {"command": "sudo reboot"})
        self.assertEqual((res.status_code, res.data["exit_code"]), (200, 1))

    def test_vi_opens_an_editor_that_writes_the_lesson_file(self):
        res = self.post("run/", {"command": "vi /tmp/note.txt"})
        self.assertEqual((res.status_code, res.data["editor"]["tool"]), (200, "vim"))
        written = self.post("run/", {"editor": {"action": "write", "content": "from vim\n"}})
        self.assertTrue(written.data["ok"], written.data)
        self.assertIn("done", self.post("run/", {"editor": {"action": "finish"}}).data)
        self.assertIn("from vim", self.post("run/", {"command": "cat /tmp/note.txt"}).data["output"])
