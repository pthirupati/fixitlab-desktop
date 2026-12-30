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


class ShellSyntaxTests(SimpleTestCase):
    def setUp(self):
        self.sh = engine().shell

    def test_mid_line_comment_is_ignored_and_quoted_or_embedded_hashes_are_not(self):
        self.assertEqual(self.sh.run("echo one # two").strip(), "one")
        self.assertEqual(self.sh.run('echo "a # b" c#d').strip(), "a # b c#d")

    def test_subshell_does_not_change_the_directory(self):
        self.sh.run("cd /root")
        self.assertEqual(self.sh.run("(cd /tmp && pwd)").strip(), "/tmp")
        self.assertEqual(self.sh.run("pwd").strip(), "/root")
        self.assertEqual(self.sh.run("(cd /tmp; pwd) && pwd").split(), ["/tmp", "/root"])
        self.assertEqual(self.sh.run("(echo b; echo a) | sort").split(), ["a", "b"])

    def test_quoted_command_substitution_keeps_newlines(self):
        self.sh.run("printf 'x\\ny\\n' > /tmp/two")
        self.assertEqual(self.sh.run('echo "$(cat /tmp/two)"').rstrip(), "x\ny")
        self.assertEqual(self.sh.run("echo $(cat /tmp/two)").strip(), "x y")
        self.sh.run('v="$(cat /tmp/two)"')
        self.assertEqual(self.sh.state.env["v"], "x\ny")

    def test_su_opens_a_session_that_exit_closes(self):
        self.sh.run("useradd deploy")
        self.sh.run("cd /tmp")
        self.sh.run("su - deploy")
        self.assertEqual(self.sh.run("whoami").strip(), "deploy")
        self.assertEqual(self.sh.run("exit").strip(), "logout")
        self.assertEqual(self.sh.run("whoami").strip(), "root")
        self.assertEqual(self.sh.run("pwd").strip(), "/tmp")

    def test_sudo_su_and_sudo_i_stay_until_exit(self):
        self.sh.run("useradd deploy")
        for command in ("sudo su - deploy", "sudo -i -u deploy"):
            self.sh.run(command)
            self.assertEqual(self.sh.run("whoami").strip(), "deploy", command)
            self.sh.run("exit")
            self.assertEqual(self.sh.run("whoami").strip(), "root", command)

    def test_a_tool_the_lab_does_not_model_says_so(self):
        self.assertIn("not available in this lab", self.sh.run("tmux"))
        self.assertIn("command not found", self.sh.run("frobnicate"))


class StreamBehaviourTests(SimpleTestCase):
    def test_ctrl_c_sets_130(self):
        _h, send = typed(engine())
        send("half a command")
        send("\x03")
        self.assertIn("130", send("echo $?\r"))

    def test_ctrl_d_leaves_the_su_session(self):
        h, send = typed(engine())
        send("useradd deploy\r")
        send("su - deploy\r")
        self.assertIn("deploy@", h.prompt)
        send("\x04")
        self.assertIn("root@", h.prompt)

    def test_tab_completes_at_the_cursor_and_keeps_the_rest(self):
        h, send = typed(engine())
        send("systemct restart")
        send("\x01" + "\x1b[C" * 8)
        send("\t")
        self.assertEqual(h._editor.buffer, "systemctl  restart")

    def test_up_arrow_reads_the_shell_history(self):
        e = engine()
        h, send = typed(e)
        send("echo kept\r")
        h2, send2 = typed(e)
        send2("\x1b[A")
        self.assertEqual(h2._editor.buffer, "echo kept")
        send2("\x15history -c\r")
        send2("\x1b[A")
        self.assertEqual(h2._editor.buffer, "")
