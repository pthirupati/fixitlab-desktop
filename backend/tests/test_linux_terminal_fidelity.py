"""Interactive terminal behaviour of the Linux lab terminal: line editing, Tab completion, history, job control, man pages."""
import time

from django.test import SimpleTestCase

from apps.labs.provisioner.simulation import man_pages, shell_term
from apps.labs.provisioner.simulation.terminal_input import TerminalLineEditor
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
    h = e.create_stream()
    drain(h)

    def send(s, wait=0.05):
        h.send(s.encode())
        return drain(h, wait)
    return h, send


class LineEditorTests(SimpleTestCase):
    def test_emacs_keys(self):
        ed = TerminalLineEditor()
        ed.process("hello world")
        ed.process("\x01")
        self.assertEqual(ed.cursor, 0)
        ed.process("\x05")
        self.assertEqual(ed.cursor, len(ed.buffer))
        ed.process("\x17")
        self.assertEqual(ed.buffer, "hello ")
        ed.process("\x19")
        self.assertEqual(ed.buffer, "hello world")
        ed.process("\x01\x0b")
        self.assertEqual(ed.buffer, "")
        ed.process("\x19")
        self.assertEqual(ed.buffer, "hello world")

    def test_ctrl_d_on_empty_line_is_eof_and_deletes_otherwise(self):
        ed = TerminalLineEditor()
        self.assertEqual(ed.process("\x04"), [("eof", "")])
        ed.process("ab\x01")
        ed.process("\x04")
        self.assertEqual(ed.buffer, "b")

    def test_tab_event_marks_the_second_tab(self):
        ed = TerminalLineEditor()
        ev = ed.process("sy\t") + ed.process("\t")
        self.assertEqual([e for e in ev if e[0] == "tab"], [("tab", "0sy"), ("tab", "1sy")])
        ed.process("s")
        self.assertEqual(ed.process("\t"), [("tab", "0sys")])

    def test_ctrl_r_reverse_search(self):
        ed = TerminalLineEditor()
        for cmd in ("systemctl status sshd", "ls /tmp", "systemctl restart sshd"):
            ed.process(cmd + "\r")
            ed.submit()
        events = ed.process("\x12sys")
        self.assertIn("systemctl restart sshd", events[-1][1])
        events = ed.process("\x12")
        self.assertIn("systemctl status sshd", events[-1][1])
        events = ed.process("\r")
        self.assertEqual(events[-1], ("submit", "systemctl status sshd"))

    def test_ctrl_r_cancel_restores_the_line(self):
        ed = TerminalLineEditor()
        ed.process("ls\r")
        ed.submit()
        ed.process("abc")
        ed.process("\x12l")
        ed.process("\x07")
        self.assertEqual(ed.buffer, "abc")
        self.assertIsNone(ed.search)

    def test_delete_and_word_motion(self):
        ed = TerminalLineEditor()
        ed.process("one two")
        ed.process("\x1b[1;5D")
        self.assertEqual(ed.cursor, 4)
        ed.process("\x1b[3~")
        self.assertEqual(ed.buffer, "one wo")


class CompletionTests(SimpleTestCase):
    def setUp(self):
        self.sh = engine().shell

    def comp(self, buf, second=False):
        return shell_term.tab_complete(self.sh, buf, second)

    def test_command_names(self):
        self.assertEqual(self.comp("systemct")["buffer"], "systemctl ")
        self.assertIn("firewall-cmd", self.comp("firewall-c")["buffer"])

    def test_systemctl_verbs_then_units(self):
        r = self.comp("systemctl rest")
        self.assertEqual(r["buffer"], "systemctl restart ")
        r = self.comp("systemctl status repo")
        self.assertEqual(r["buffer"], "systemctl status reportd")
        r = self.comp("systemctl status reportd-c")
        self.assertEqual(r["buffer"], "systemctl status reportd-cleanup.service ")

    def test_second_tab_lists_ambiguous_candidates(self):
        first = self.comp("systemctl sta")
        self.assertTrue(first["bell"] and first["list"] is None)
        second = self.comp("systemctl sta", second=True)
        self.assertIn("start", second["list"])
        self.assertIn("status", second["list"])

    def test_common_prefix_is_inserted(self):
        r = self.comp("systemctl is-")
        self.assertEqual(r["buffer"], "systemctl is-")  # is-active / is-enabled / is-failed share only 'is-'
        r = self.comp("systemctl daemon-r")
        self.assertEqual(r["buffer"], "systemctl daemon-reload ")

    def test_paths_directories_get_a_slash_and_cd_lists_only_directories(self):
        self.assertEqual(self.comp("ls /opt/rep")["buffer"], "ls /opt/reportd/")
        self.assertEqual(self.comp("cd /opt/reportd/e")["buffer"], "cd /opt/reportd/etc/")
        cands, _ = shell_term.complete(self.sh, "cd /opt/reportd/")
        self.assertTrue(all(c.endswith("/") for c in cands))
        cands, _ = shell_term.complete(self.sh, "cat /opt/reportd/")
        self.assertIn("/opt/reportd/bin/", cands)

    def test_users_and_groups(self):
        self.sh.run("useradd alice")
        self.assertEqual(self.comp("usermod -aG wheel ali")["buffer"], "usermod -aG wheel alice ")
        self.assertEqual(self.comp("chown ali")["buffer"], "chown alice ")

    def test_after_sudo_and_pipe_a_command_is_completed(self):
        self.assertEqual(self.comp("sudo systemct")["buffer"], "sudo systemctl ")
        self.assertEqual(self.comp("cat x | gre")["buffer"], "cat x | grep ")

    def test_variables(self):
        self.assertIn("$HOME", shell_term.complete(self.sh, "echo $HO")[0])

    def test_no_match_rings_the_bell_and_keeps_the_line(self):
        r = self.comp("qqqqzzz")
        self.assertTrue(r["bell"])
        self.assertEqual(r["buffer"], "qqqqzzz")


class HistoryTests(SimpleTestCase):
    def setUp(self):
        self.sh = engine().shell

    def test_expansions(self):
        for c in ("ls /tmp", "systemctl status sshd", "echo one two"):
            shell_term.record_history(self.sh, c)
        self.assertEqual(shell_term.expand_history(self.sh, "!!")[0], "echo one two")
        self.assertEqual(shell_term.expand_history(self.sh, "sudo !!")[0], "sudo echo one two")
        self.assertEqual(shell_term.expand_history(self.sh, "!1")[0], "ls /tmp")
        self.assertEqual(shell_term.expand_history(self.sh, "!-2")[0], "systemctl status sshd")
        self.assertEqual(shell_term.expand_history(self.sh, "!sys")[0], "systemctl status sshd")
        self.assertEqual(shell_term.expand_history(self.sh, "ls !$")[0], "ls two")
        self.assertEqual(shell_term.expand_history(self.sh, "^one^three")[0], "echo three two")
        self.assertIn("event not found", shell_term.expand_history(self.sh, "!nosuch")[2])
        self.assertEqual(shell_term.expand_history(self.sh, "echo '!!'")[0], "echo '!!'")

    def test_history_builtin(self):
        for c in ("ls", "pwd", "date"):
            shell_term.record_history(self.sh, c)
        out = self.sh.run("history")
        self.assertIn("    1  ls", out)
        self.assertEqual(self.sh.run("history 2").splitlines()[0].strip(), "2  pwd")
        self.sh.run("history -d 1")
        self.assertNotIn("  ls", self.sh.run("history"))
        self.sh.run("history -c")
        self.assertEqual(self.sh.run("history"), "")


class JobControlTests(SimpleTestCase):
    def test_background_sleep_job_lifecycle(self):
        sh = engine().shell
        out = sh.run("sleep 300 &")
        self.assertRegex(out, r"^\[1\] \d+$")
        self.assertIn("Running", sh.run("jobs"))
        self.assertIn("sleep 300 &", sh.run("jobs"))
        self.assertIn("sleep 300", sh.run("ps -ef"))
        self.assertEqual(sh.run("kill %1"), "")
        self.assertEqual(sh.run("jobs"), "")
        self.assertIn("Terminated", shell_term.pop_notices(sh))
        self.assertNotIn("sleep 300", sh.run("ps -ef"))

    def test_fg_bg_and_stopped_state(self):
        sh = engine().shell
        sh.run("sleep 300 &")
        sh.run("sleep 500 &")
        jobs = sh.run("jobs").splitlines()
        self.assertTrue(jobs[0].startswith("[1]-") and jobs[1].startswith("[2]+"))
        self.assertEqual(sh.run("fg %1"), "sleep 300")
        fg = shell_term.take_pending_fg(sh)
        self.assertEqual(fg.job_id, 1)
        self.assertIn("Stopped", shell_term.stop_foreground(sh, fg))
        self.assertIn("Stopped", sh.run("jobs"))
        self.assertIn("[1]", sh.run("bg %1"))
        self.assertIn("no such job", sh.run("fg %9"))

    def test_quick_command_in_background_reports_done(self):
        sh = engine().shell
        out = sh.run("echo hello &")
        self.assertIn("hello", out)
        self.assertIn("Done", shell_term.pop_notices(sh))

    def test_sleep_job_finishes_by_itself(self):
        sh = engine().shell
        sh.run("sleep 1 &")
        time.sleep(1.2)
        self.assertEqual(sh.run("jobs"), "")
        self.assertIn("Done", shell_term.pop_notices(sh))

    def test_foreground_spec(self):
        sh = engine().shell
        self.assertEqual(shell_term.foreground_spec(sh, "sleep 5").duration, 5)
        self.assertEqual(shell_term.foreground_spec(sh, "sleep 2m").duration, 120)
        self.assertIsNone(shell_term.foreground_spec(sh, "sleep 5 &"))
        self.assertIsNone(shell_term.foreground_spec(sh, "sleep 5; echo hi"))
        self.assertIsNone(shell_term.foreground_spec(sh, "tail -n 5 /var/log/messages"))
        self.assertIsNone(shell_term.foreground_spec(sh, "tail -f /var/log/messages").duration)

    def test_reboot_kills_jobs(self):
        e = engine()
        e._handle_shell("sleep 300 &")
        self.assertIn("sleep 300", e._handle_shell("jobs"))
        e._handle_shell("reboot")
        self.assertEqual(e._handle_shell("jobs"), "")
        self.assertNotIn("sleep 300", e._handle_shell("ps -ef"))


class StreamBehaviourTests(SimpleTestCase):
    def test_tab_completes_in_the_stream_and_second_tab_lists(self):
        h, send = typed(engine())
        self.assertIn("systemctl ", send("systemct\t"))
        send("\x15")
        self.assertIn("\x07", send("systemctl sta\t"))
        out = send("\t")
        self.assertIn("start", out)
        self.assertIn("status", out)

    def test_ctrl_c_interrupts_a_foreground_sleep_and_ctrl_z_stops_it(self):
        h, send = typed(engine())
        send("sleep 300\r")
        self.assertIn("^C", send("\x03"))
        send("sleep 300\r")
        out = send("\x1a")
        self.assertIn("Stopped", out)
        self.assertIn("Stopped", send("jobs\r"))

    def test_foreground_sleep_returns_the_prompt_when_done(self):
        h, send = typed(engine())
        send("sleep 0.3\r")
        self.assertIn("root@", drain(h, 0.7))
        self.assertIn("hi", send("echo hi\r"))

    def test_history_expansion_is_echoed_and_executed(self):
        h, send = typed(engine())
        send("echo first\r")
        out = send("!!\r")
        self.assertIn("echo first", out)
        self.assertIn("first", out)
        self.assertIn("event not found", send("!zzz\r"))

    def test_ctrl_d_on_empty_line_logs_out_message(self):
        h, send = typed(engine())
        self.assertIn("logout", send("\x04"))


class ManPageTests(SimpleTestCase):
    def setUp(self):
        self.sh = engine().shell

    def test_man_page_has_standard_sections(self):
        out = self.sh.run("man systemctl")
        for sec in ("NAME", "SYNOPSIS", "DESCRIPTION", "OPTIONS", "EXAMPLES", "SEE ALSO"):
            self.assertIn(sec, out)
        self.assertIn("daemon-reload", out)

    def test_sections_and_unknown(self):
        self.assertIn("FSTAB(5)", self.sh.run("man 5 fstab"))
        self.assertIn("No manual entry for nosuchcmd", self.sh.run("man nosuchcmd"))
        self.assertIn("What manual page", self.sh.run("man"))
        self.assertEqual(self.sh.state.last_exit_code, 1)

    def test_whatis_and_apropos(self):
        self.assertIn("list directory contents", self.sh.run("whatis ls"))
        self.assertIn("firewall-cmd", self.sh.run("apropos firewall"))
        self.assertIn("nothing appropriate", self.sh.run("whatis nosuchcmd"))

    def test_dash_dash_help(self):
        out = self.sh.run("ls --help")
        self.assertTrue(out.startswith("Usage: ls [OPTION]... [FILE]..."))
        self.assertIn("-l", out)
        self.assertIn("Usage: chmod", self.sh.run("chmod --help"))

    def test_every_page_renders(self):
        for (name, sec) in man_pages.P:
            self.assertIn(name.upper(), man_pages.render_man(name, sec))
        self.assertGreaterEqual(len(man_pages.P), 70)


class FidelityOfBaseCommands(SimpleTestCase):
    def test_date_who_last_are_not_canned(self):
        sh = engine().shell
        self.assertNotIn("Jun 14", sh.run("date"))
        self.assertRegex(sh.run("date +%F"), r"^\d{4}-\d\d-\d\d$")
        self.assertRegex(sh.run("who -b"), r"system boot\s+\d{4}-\d\d-\d\d \d\d:\d\d")
        self.assertIn("reboot   system boot", sh.run("last reboot"))
