"""Lab terminal behaviour a learner compares with a real RHEL host: prompt, shell syntax, sessions, hidden input."""
import time

from django.test import SimpleTestCase

from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine


def engine(slug="lx-unit-bad-execstart"):
    return UnifiedSimulationEngine(slug, "rhel")


def drain(holder, wait=0.05):
    time.sleep(wait)
    out = b""
    while not holder._out_q.empty():
        out += holder._out_q.get()
    return out.decode()


def typed(e):
    holder = e.create_stream()
    drain(holder)

    def send(text, wait=0.05):
        holder.send(text.encode())
        return drain(holder, wait)
    return holder, send


class PromptTests(SimpleTestCase):
    def test_root_home_is_a_tilde_and_deeper_paths_show_the_last_name(self):
        sh = engine().shell
        sh.run("cd /root")
        self.assertIn(" ~]# ", sh.prompt)
        sh.run("cd /etc/sysconfig")
        self.assertIn(" sysconfig]# ", sh.prompt)
        sh.run("cd /")
        self.assertIn(" /]# ", sh.prompt)

    def test_no_blank_line_before_the_prompt(self):
        h, send = typed(engine())
        out = send("echo hi\r")
        self.assertIn("hi\r\n" + h.prompt, out)
        self.assertNotIn("\r\n\r\n", out)
        out = send("true\r")
        self.assertEqual(out, "\r\n" + h.prompt)

    def test_no_blank_line_after_clear_screen(self):
        h, send = typed(engine())
        self.assertNotIn("\r\n" + h.prompt, send("\x0c"))
