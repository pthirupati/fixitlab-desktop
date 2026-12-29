"""The end-to-end projects share one environment, so their stages depend on each other's real state.

test_lessons proves every step is refused on an untouched machine and passes with its documented commands; this adds
the cross-technology claims and the change gate.
"""
from django.test import TestCase

from apps.tutorials import lesson_runtime as runtime
from apps.tutorials.lessons import get_lesson
from apps.tutorials.lessons.capstones import LESSONS


class CapstoneTests(TestCase):
    def test_every_stage_is_solvable_in_order(self):
        for lesson in LESSONS:
            env = runtime.LessonEnv(lesson)
            for step in lesson.steps:
                if step.kind not in ("run", "task"):
                    continue
                outputs = [(c, *env.run(c)) for c in step.commands]
                done, detail = runtime.check_step(env, step)
                with self.subTest(lesson=lesson.slug, step=step.id):
                    self.assertTrue(done, f"{detail} :: " + " | ".join(f"$ {c} [{code}] {out[:400]}" for c, out, code in outputs))

    def test_the_consoles_of_a_project_share_one_environment(self):
        env = runtime.LessonEnv(get_lesson("project-ai-inference-gpu"))
        self.assertEqual({c.sid for c in env.consoles.values()}, {env.env_id})
        env.run("dc fail gpu-node-01")
        self.assertIn("NotReady", env.run("kubectl get nodes")[0])

    def test_change_controlled_actions_are_refused_until_approved(self):
        env = runtime.LessonEnv(get_lesson("project-web-platform-vsphere"))
        for command in ("vc vm poweroff api-prod-01", "vc vm reset api-prod-01", "vc vm delete api-prod-01"):
            output, code = env.run(command)
            self.assertEqual(code, 1, command)
            self.assertIn("Change control", output, command)
        self.assertEqual(env.consoles["p-vsphere"].vm("api-prod-01")["power"], "poweredOn")

    def test_a_replayed_machine_reaches_the_same_state(self):
        lesson = get_lesson("project-web-platform-vsphere")
        commands = [c for step in lesson.steps if step.kind in ("run", "task") for c in step.commands]
        env = runtime.sync(runtime._Slot(), lesson, commands)
        for step in lesson.steps:
            if step.id in ("closure", "backup", "upgrade"):
                self.assertTrue(runtime.check_step(env, step)[0], step.id)
