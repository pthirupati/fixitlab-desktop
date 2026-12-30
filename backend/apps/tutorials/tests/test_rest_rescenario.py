"""The Docker, Kubernetes, Linux and RHEL incident lessons have their own scenarios, and the simulator behaves like the tools."""

from django.test import SimpleTestCase

from apps.labs.provisioner.simulation import linux_labs
from apps.tutorials import lesson_runtime as runtime
from apps.tutorials import lesson_worlds_rescenario as worlds
from apps.tutorials.lessons import engine_depth, get_lesson, linux_depth
from apps.tutorials.lessons.base import TASK
from apps.vmware_sim import docker_labs, k8s_labs


class OwnScenarioTests(SimpleTestCase):
    def test_docker_and_kubernetes_lessons_do_not_use_a_graded_world(self):
        for lesson in engine_depth.LESSONS:
            with self.subTest(lesson=lesson.slug):
                self.assertEqual(len(lesson.consoles), 1)
                name, key = lesson.consoles[0]
                self.assertIn(name, ("dockerhost-world", "kube-world"))
                self.assertTrue(key.startswith("resc-"), key)
                self.assertIn(key, worlds.WORLDS)
                self.assertFalse(docker_labs.LABS.has_lab(key))
                self.assertFalse(k8s_labs.LABS.has_lab(key))

    def test_linux_lessons_do_not_use_a_graded_machine(self):
        own = {build for key, build in worlds.WORLDS.items() if key.startswith(("resc-linux-", "resc-rhel-"))}
        for lesson in linux_depth.LESSONS:
            with self.subTest(lesson=lesson.slug):
                self.assertIn(lesson.setup, own)
        self.assertFalse(set(worlds.WORLDS) & set(linux_labs.LABS))

    def test_every_scenario_starts_broken(self):
        for lesson in (*engine_depth.LESSONS, *linux_depth.LESSONS):
            with self.subTest(lesson=lesson.slug):
                env = runtime.LessonEnv(lesson)
                for step in lesson.steps:
                    if step.kind == TASK:
                        self.assertFalse(runtime.check_step(env, step)[0])


class MaskedUnitTests(SimpleTestCase):
    def setUp(self):
        self.env = runtime.LessonEnv(get_lesson("docker-runtime-architecture"))

    def run_line(self, command):
        return self.env.run(command)

    def test_a_masked_unit_refuses_start_and_enable(self):
        output, code = self.run_line("systemctl is-enabled containerd")
        self.assertEqual((output.strip(), code), ("masked", 1))
        output, _ = self.run_line("systemctl status containerd")
        self.assertIn("Loaded: masked", output)
        output, code = self.run_line("sudo systemctl start containerd")
        self.assertNotEqual(code, 0)
        self.assertIn("Unit containerd.service is masked.", output)
        output, code = self.run_line("sudo systemctl enable containerd")
        self.assertNotEqual(code, 0)
        self.assertIn("is masked", output)

    def test_restarting_docker_does_not_start_a_masked_containerd(self):
        self.run_line("sudo systemctl restart docker")
        output, _ = self.run_line("systemctl is-active containerd")
        self.assertEqual(output.strip(), "inactive")

    def test_unmask_then_start_works(self):
        output, code = self.run_line("sudo systemctl unmask containerd")
        self.assertEqual(code, 0)
        self.assertIn('Removed "/etc/systemd/system/containerd.service".', output)
        self.assertEqual(self.run_line("sudo systemctl start containerd")[1], 0)
        output, code = self.run_line("sudo systemctl mask containerd")
        self.assertEqual(code, 0)
        self.assertIn("Created symlink /etc/systemd/system/containerd.service", output)
        # masking does not stop a running unit
        self.assertEqual(self.run_line("systemctl is-active containerd")[0].strip(), "active")


class SnapshotStatusTests(SimpleTestCase):
    def test_simple_and_table_output(self):
        env = runtime.LessonEnv(get_lesson("kubernetes-etcd-snapshot"))
        output, code = env.run(engine_depth._ETCD)  # noqa: SLF001
        self.assertEqual(code, 0, output)
        status = "ssh cp-1 sudo etcdutl snapshot status /var/backups/etcd/before-sandbox.db"
        output, code = env.run(status)
        self.assertEqual(code, 0, output)
        self.assertRegex(output.strip(), r"^[0-9a-f]{8}, \d+, \d+, \d+ kB$")
        output, code = env.run(status + " -w table")
        self.assertEqual(code, 0, output)
        for heading in ("HASH", "REVISION", "TOTAL KEYS", "TOTAL SIZE"):
            self.assertIn(heading, output)
