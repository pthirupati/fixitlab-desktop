"""Simulator behaviour the storage-group lessons rely on."""
from django.test import SimpleTestCase

from apps.tutorials import lesson_runtime as runtime
from apps.tutorials.lessons import get_lesson


class SingleQuotedArithmeticTests(SimpleTestCase):
    def test_single_quotes_keep_arithmetic_literal(self):
        env = runtime.LessonEnv(get_lesson("linux-permissions"))
        env.run("echo 'n=$((n+1))' > /tmp/count.sh")
        self.assertEqual(env.run("cat /tmp/count.sh")[0], "n=$((n+1))")

    def test_arithmetic_still_expands_elsewhere(self):
        env = runtime.LessonEnv(get_lesson("linux-permissions"))
        self.assertEqual(env.run("echo $((2+3))")[0], "5")
        self.assertEqual(env.run('echo "it\'s $((2+3))"')[0], "it's 5")


class ScriptArgumentTests(SimpleTestCase):
    def test_missing_arguments_are_empty_inside_a_script(self):
        env = runtime.LessonEnv(get_lesson("linux-permissions"))
        env.run("echo 'echo \"count=$# first=[$1]\"' > /tmp/args.sh")
        self.assertEqual(env.run("bash /tmp/args.sh")[0], "count=0 first=[]")
        self.assertEqual(env.run("bash /tmp/args.sh one two")[0], "count=2 first=[one]")


class QuietIsActiveTests(SimpleTestCase):
    def test_quiet_prints_nothing_and_keeps_the_status(self):
        env = runtime.LessonEnv(get_lesson("linux-permissions"))
        self.assertEqual(env.run("systemctl is-active --quiet sshd"), ("", 0))
        self.assertEqual(env.run("systemctl is-active sshd"), ("active", 0))


class AzureCliTests(SimpleTestCase):
    def _env(self):
        return runtime.LessonEnv(get_lesson("azure-data-disk-swap"))

    def test_attach_names_the_disk_with_name(self):
        env = self._env()
        env.run("az disk create --resource-group rg-data --name disk-new --size-gb 8")
        self.assertEqual(env.run("az vm disk attach --vm-name vm-db01 --name disk-new")[1], 0)

    def test_snapshot_create_keeps_the_given_name(self):
        env = self._env()
        self.assertEqual(env.run("az snapshot create --name snap-a --source disk-db-old")[1], 0)
        self.assertIn("snap-a", env.run("az snapshot list")[0])


class GcloudStorageTests(SimpleTestCase):
    def test_public_access_prevention_is_a_boolean_flag(self):
        env = runtime.LessonEnv(get_lesson("gcp-bucket-lockdown"))
        url = "gs://acme-invoices-4821"
        env.run(f"gcloud storage buckets update {url} --public-access-prevention")
        self.assertIn("public_access_prevention: enforced", env.run(f"gcloud storage buckets describe {url}")[0])
        env.run(f"gcloud storage buckets update {url} --no-public-access-prevention")
        self.assertIn("public_access_prevention: inherited", env.run(f"gcloud storage buckets describe {url}")[0])
