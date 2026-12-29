"""The command audit (tools/audit_commands.py) reads commands out of lab text, and the engine gaps it found."""
import importlib.util
import sys
from pathlib import Path

from django.test import SimpleTestCase

from apps.labs.provisioner.simulation import linux_labs, linux_world
from apps.labs.provisioner.simulation.rhel_os import RHELOSState
from apps.labs.provisioner.simulation.rhel_shell import RHELShell

TOOLS = Path(__file__).resolve().parents[2] / "tools"


def load_audit():
    sys.path.insert(0, str(TOOLS))
    try:
        spec = importlib.util.spec_from_file_location("audit_commands", TOOLS / "audit_commands.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(TOOLS))


class ReadingLabTextTests(SimpleTestCase):
    def setUp(self):
        self.audit = load_audit()

    def test_prose_and_syntax_notation_are_not_commands(self):
        pieces = self.audit.pieces
        self.assertEqual(pieces("kubectl get pods -n shop; fix the ConfigMap"), ["kubectl get pods -n shop"])
        self.assertEqual(pieces("kubectl get deploy cart -n shop -> READY 2/2"), ["kubectl get deploy cart -n shop"])
        self.assertEqual(pieces("dnf updateinfo summary|list|info"), [])
        self.assertEqual(pieces("usermod -aG render,video ..."), [])
        self.assertEqual(pieces("docker rm -f a (2) docker rm -f b"), ["docker rm -f a", "docker rm -f b"])
        self.assertEqual(pieces("ipmitool sel list shows DIMM_B2 errors"), ["ipmitool sel list"])

    def test_walkthrough_backticks_and_fences(self):
        found = self.audit.from_text("Full solution:\n1. systemctl restart nginx\nThen run `ss -ltnp` and read the port.",
                                     lambda block: block.split("\n"))
        self.assertEqual(found, ["systemctl restart nginx", "ss -ltnp"])
        self.assertEqual(self.audit.from_text("There is no `docker rollout`.", None), [])

    def test_device_lines_keep_their_order_and_repeats(self):
        lines = ["R1 | configure terminal", "R1 | end", "R1 | configure terminal", "lsmod | grep tun"]
        typed = self.audit.device_lines({"solution": {"commands_run": lines}}, ["R1"], lines)
        self.assertEqual([line for _text, _device, line in typed], ["configure terminal", "end", "configure terminal"])


class EngineGapTests(SimpleTestCase):
    """Both terminals: the plain one and the one of the graded Linux labs."""

    def shells(self):
        plain = RHELShell(RHELOSState())
        graded = RHELShell(RHELOSState())
        linux_labs.begin(graded.state, "lx-command-audit")
        linux_world.install(graded)
        return {"plain": plain, "graded": graded}

    def test_ls_n_shows_numbers(self):
        for name, shell in self.shells().items():
            with self.subTest(name):
                shell.run("touch /tmp/a")
                self.assertEqual(shell.run("ls -ln /tmp/a").split()[2:4], ["0", "0"])

    def test_sort_z_keeps_nul_records(self):
        shell = self.shells()["graded"]
        self.assertEqual(shell.run(r"printf 'b\0a\0' | sort -z | tr '\0' ','").strip(), "a,b,")
