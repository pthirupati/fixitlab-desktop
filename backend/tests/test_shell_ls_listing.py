"""``ls`` must show files a lab preset planted inside a directory it created."""

from django.test import SimpleTestCase

from apps.labs.provisioner.simulation.rhel_os import RHELOSState
from apps.labs.provisioner.simulation.rhel_shell import RHELShell


class ShellListingTests(SimpleTestCase):
    def setUp(self):
        self.shell = RHELShell(RHELOSState())
        st = self.shell.state
        st._mkdir("/etc/nginx")
        st._mkdir("/etc/nginx/sites-enabled")
        st._write_file("/etc/nginx/sites-enabled/default", "server {\n    listn 80;\n}\n")
        st._write_file("/etc/nginx/.hidden", "x\n")

    def test_preset_files_are_listed_and_dotfiles_need_a_flag(self):
        self.assertEqual(self.shell.run("ls /etc/nginx/sites-enabled").strip(), "default")
        self.assertEqual(self.shell.run("ls /etc/nginx").strip(), "sites-enabled")
        self.assertIn(".hidden", self.shell.run("ls -a /etc/nginx"))

    def test_several_paths_and_removal(self):
        out = self.shell.run("ls /etc/nginx/sites-enabled /etc/nginx")
        self.assertIn("/etc/nginx/sites-enabled:\ndefault", out)
        self.assertIn("/etc/nginx:\nsites-enabled", out)
        self.shell.run("rm /etc/nginx/sites-enabled/default")
        self.assertEqual(self.shell.run("ls /etc/nginx/sites-enabled").strip(), "")
