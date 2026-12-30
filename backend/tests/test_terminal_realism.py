"""Lab terminal behaviour a learner compares with a real RHEL host: prompt, shell syntax, sessions, hidden input."""
import time

from django.test import SimpleTestCase

from apps.labs.provisioner.simulation import shell_term
from apps.labs.provisioner.simulation.shell import SimulationStreamHolder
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
        self.assertEqual(out, "true\r\n" + h.prompt)  # the typed characters are echoed, then the prompt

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

    def test_the_stream_says_when_input_is_a_password(self):
        h, send = typed(engine())
        self.assertFalse(h.hidden_input)
        send("passwd\r")
        self.assertTrue(h.hidden_input)
        send("\x03")
        self.assertFalse(h.hidden_input)


def settle(holder, until, limit=8.0):
    """Collect output until `until(text)` or the time is up."""
    text, end = "", time.time() + limit
    while time.time() < end:
        text += drain(holder, 0.05)
        if until(text):
            break
    return text


class ForegroundProgramTests(SimpleTestCase):
    def test_tail_follow_shows_what_is_appended_and_ctrl_c_stops_it(self):
        e = engine()
        e.shell.run("printf 'old\\n' > /tmp/app.log")
        h, send = typed(e)
        out = send("tail -f /tmp/app.log\r")
        self.assertIn("old", out)
        self.assertNotIn("follow tick", out)
        self.assertNotIn(h.prompt, out)
        e.shell.run("echo fresh-line >> /tmp/app.log")
        self.assertIn("fresh-line", settle(h, lambda t: "fresh-line" in t))
        out = send("\x03")
        self.assertIn("^C", out)
        self.assertIn(h.prompt, out)
        self.assertIn("130", send("echo $?\r"))

    def test_tail_follow_through_grep(self):
        e = engine()
        e.shell.run("printf 'x\\n' > /tmp/app.log")
        h, send = typed(e)
        send("tail -f /tmp/app.log | grep ERROR\r")
        e.shell.run("echo INFO-ok >> /tmp/app.log")
        e.shell.run("echo ERROR-bad >> /tmp/app.log")
        out = settle(h, lambda t: "ERROR-bad" in t)
        self.assertIn("ERROR-bad", out)
        self.assertNotIn("INFO-ok", out)
        send("\x03")

    def test_top_redraws_and_q_leaves_it(self):
        h, send = typed(engine())
        self.assertIn("load average", send("top -d 0.5\r"))
        self.assertIn("load average", settle(h, lambda t: "load average" in t))
        self.assertIn(h.prompt, send("q"))
        self.assertIsNone(h._prog)

    def test_watch_runs_the_command_again(self):
        e = engine()
        h, send = typed(e)
        e.shell.run("echo one > /tmp/w")
        self.assertIn("one", send("watch -n 0.3 cat /tmp/w\r"))
        e.shell.run("echo two > /tmp/w")
        self.assertIn("two", settle(h, lambda t: "two" in t))
        send("\x03")
        self.assertIsNone(h._prog)

    def test_vmstat_without_an_interval_returns_at_once(self):
        h, send = typed(engine())
        self.assertIn(h.prompt, send("vmstat\r"))

    def test_ping_runs_until_ctrl_c_and_prints_statistics(self):
        h, send = typed(engine())
        send("ping 127.0.0.1\r")
        out = settle(h, lambda t: "icmp_seq=2" in t)
        self.assertIn("icmp_seq=2", out)
        out = send("\x03")
        self.assertIn("ping statistics", out)
        self.assertIn("0% packet loss", out)
        self.assertIn(h.prompt, out)

    def test_less_pages_searches_and_quits(self):
        e = engine()
        e.shell.run("seq 1 100 > /tmp/n")
        h, send = typed(e)
        h.resize_pty(80, 10)
        out = send("less /tmp/n\r")
        self.assertIn("\x1b[?1049h", out)
        self.assertIn("\r\n9\r\n", out)
        self.assertNotIn("\r\n10\r\n", out)
        self.assertIn("\x1b[2J10\r\n", send(" "))  # the next page starts at the top of a cleared screen
        self.assertIn("100", send("G"))
        send("g")
        self.assertIn("50\r\n51", send("/50\r"))
        out = send("q")
        self.assertIn("\x1b[?1049l", out)
        self.assertIn(h.prompt, out)

    def test_more_pages_and_short_output_returns(self):
        e = engine()
        e.shell.run("seq 1 100 > /tmp/n")
        h, send = typed(e)
        h.resize_pty(80, 10)
        self.assertIn("--More--", send("cat /tmp/n | more\r"))
        self.assertIn(h.prompt, send("q"))
        self.assertIn(h.prompt, send("seq 1 3 | more\r"))

    def test_python_prompt_keeps_state(self):
        e = engine()
        calls = []

        def run(source, name, argv):  # the confined runner is tested elsewhere; record what it would get
            calls.append(source)
            return ""
        e.shell._run_python_source = run
        h, send = typed(e)
        self.assertIn(">>> ", send("python3\r"))
        send("x = 2\r")
        self.assertIn("... ", send("if x:\r"))
        send("    print(x)\r")
        send("\r")
        self.assertEqual(len(calls), 2)
        self.assertIn("x = 2", calls[1])
        compile(calls[1], "<driver>", "exec")
        self.assertIn("KeyboardInterrupt", send("\x03"))
        send("\x04")
        self.assertIn("root@", h.prompt)


class HiddenInputTests(SimpleTestCase):
    def test_passwd_does_not_echo_or_keep_the_password(self):
        e = engine()
        h, send = typed(e)
        send("useradd deploy\r")
        self.assertIn("New password: ", send("passwd deploy\r"))
        out = send("S3cret-pw\r")
        self.assertIn("Retype new password: ", out)
        out += send("S3cret-pw\r")
        self.assertNotIn("S3cret-pw", out)
        self.assertIn("updated successfully", out)
        self.assertNotIn("S3cret-pw", "".join(shell_term.hist(e.shell)))

    def test_mismatched_passwords_are_refused(self):
        h, send = typed(engine())
        send("passwd\r")
        send("one\r")
        self.assertIn("do not match", send("two\r"))

    def test_boot_login_password_is_hidden(self):
        holder = SimulationStreamHolder(lambda line: f"got {len(line)}", prompt="", secret_line=lambda: not done)
        done = []
        drain(holder)
        holder.send(b"redhat")
        self.assertEqual(drain(holder), "")


class TabTests(SimpleTestCase):
    def test_a_second_tab_is_its_own_login_on_the_same_host(self):
        e = engine()
        first, send1 = typed(e)
        second = e.create_stream()
        second.open_tab()
        drain(second)

        def send2(text):
            second.send(text.encode())
            return drain(second)

        send1("cd /etc\r")
        send2("cd /tmp\r")
        self.assertIn("/etc", send1("pwd\r"))
        self.assertIn("/tmp", send2("pwd\r"))
        send1("useradd deploy\r")
        send2("su - deploy\r")
        self.assertIn("root", send1("whoami\r"))
        self.assertIn("deploy", send2("whoami\r"))
        send2("exit\r")
        send2("echo shared > /tmp/both\r")
        self.assertIn("shared", send1("cat /tmp/both\r"))
