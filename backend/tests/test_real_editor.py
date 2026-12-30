"""vi/nano and the commands that open an editor: the server side of the editor the page shows, and the lab terminal's keys."""
import base64
import json
import queue
import re
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.labs import playground_engine as pg
from apps.labs.editor_core import apply_frame, console_request
from apps.labs.provisioner.simulation.base_sim import BaseRHELSimulator
from apps.vmware_sim import docker_engine, gpu_engine, netlab_engine
from tests.test_docker_labs import SLUGS as DOCKER_SLUGS
from tests.test_netlab_labs import FIX as NETLAB_FIX

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "editor-tests"}}


def drain(holder) -> str:
    out = b""
    while True:
        try:
            item = holder._out_q.get_nowait()
        except queue.Empty:
            return out.decode("utf-8", errors="replace")
        out += item if isinstance(item, bytes) else str(item).encode()


def frames(text: str) -> list[tuple[str, dict]]:
    return [(kind, json.loads(base64.b64decode(body))) for kind, body in re.findall(r"\x1b\]7777;(\w+);([^\x07]*)\x07", text)]


class EditorCase(SimpleTestCase):
    def setUp(self):
        self.sim = BaseRHELSimulator()
        self.shell = self.sim.shell

    def open(self, command):
        output = self.shell.run(command)
        self.assertIsNotNone(self.shell.state.editor, output)
        return self.shell.state.editor.describe()

    def write(self, content, **extra):
        return apply_frame(self.shell.state, {"action": "write", "content": content, **extra})

    def finish(self, choice=None):
        return apply_frame(self.shell.state, {"action": "finish", "choice": choice})

    def read(self, path):
        return self.shell.state.read_file(path)


class EditorFileTests(EditorCase):
    def test_every_editor_name_opens_the_file_with_its_content(self):
        self.shell.run("echo hello > /tmp/a.txt")
        for command, tool in (("vi", "vim"), ("vim", "vim"), ("view", "view"), ("nano", "nano")):
            opened = self.open(f"{command} /tmp/a.txt")
            self.assertEqual((opened["tool"], opened["content"].strip()), (tool, "hello"), command)
            self.finish()
        self.assertIsNone(self.shell.state.editor)

    def test_write_saves_and_quitting_removes_the_swap_file(self):
        self.open("vi /tmp/new.conf")
        self.assertIsNotNone(self.read("/tmp/.new.conf.swp"))
        self.assertTrue(self.write("port=8080\n")["ok"])
        self.finish()
        self.assertEqual(self.read("/tmp/new.conf"), "port=8080\n")
        self.assertIsNone(self.read("/tmp/.new.conf.swp"))

    def test_another_user_cannot_write_a_root_file(self):
        self.shell.run("useradd bob")
        self.shell.run("su - bob")
        opened = self.open("vi /etc/hosts")
        self.assertTrue(opened["readonly"])
        before = self.read("/etc/hosts")
        for force in (False, True):
            result = self.write("broken\n", force=force)
            self.assertFalse(result["ok"], result)
        self.assertEqual(self.read("/etc/hosts"), before)

    def test_a_read_only_file_needs_a_forced_write(self):
        self.shell.run("echo a > /tmp/ro")
        self.shell.run("chmod 400 /tmp/ro")
        self.assertTrue(self.open("vi /tmp/ro")["readonly"])
        self.finish()


class CommandsThatOpenAnEditorTests(EditorCase):
    def test_crontab_e_installs_what_was_written(self):
        self.open("crontab -e")
        self.write("*/5 * * * * /usr/local/bin/backup.sh\n")
        self.assertIn("installing new crontab", self.finish()["done"])
        self.assertIn("backup.sh", self.shell.run("crontab -l"))

    def test_crontab_with_errors_asks_and_can_be_discarded(self):
        self.open("crontab -e")
        self.write("every day do it\n")
        self.assertIn("ask", self.finish())
        self.assertIn("discarded", self.finish("n")["done"])
        self.assertNotIn("every day", self.shell.run("crontab -l"))

    def test_visudo_refuses_a_broken_sudoers(self):
        before = self.read("/etc/sudoers")
        self.open("visudo")
        self.write("this is not sudoers\n")
        self.assertIn("ask", self.finish())
        self.finish("x")
        self.assertEqual(self.read("/etc/sudoers"), before)

    def test_git_commit_without_a_message_takes_it_from_the_editor(self):
        for command in ("mkdir -p /tmp/repo", "cd /tmp/repo", "git init", "echo one > f.txt", "git add f.txt"):
            self.shell.run(command)
        opened = self.open("git commit")
        self.write("Add f\n" + opened["content"])
        self.finish()
        self.assertIn("Add f", self.shell.run("git log --oneline"))

    def test_console_lines_that_are_not_an_editor_are_left_alone(self):
        self.assertEqual(console_request("sudo vim /etc/x")["path"], "/etc/x")
        self.assertTrue(console_request("sudo vim /etc/x")["sudo"])
        self.assertIsNone(console_request("cat /etc/x | vi -"))
        self.assertIsNone(console_request("ls /etc"))


class TerminalKeyTests(SimpleTestCase):
    def setUp(self):
        self.sim = BaseRHELSimulator()
        self.holder = self.sim.create_stream()
        drain(self.holder)

    def read(self, path):
        return (self.sim.shell.state.read_file(path) or "").strip()

    def test_the_terminal_announces_the_editor_and_takes_its_frames(self):
        self.holder.send(b"vi /tmp/osc.txt\r")
        kinds = frames(drain(self.holder))
        self.assertEqual(kinds[0][0], "open")
        self.holder.editor_action({"action": "write", "content": "typed in vim\n", "request": 1})
        self.holder.editor_action({"action": "finish", "request": 2})
        self.assertEqual([k for k, _ in frames(drain(self.holder))], ["result", "result"])
        self.assertEqual(self.read("/tmp/osc.txt"), "typed in vim")

    def test_a_pasted_block_runs_line_by_line(self):
        self.holder.send(b"echo one > /tmp/p1\recho two > /tmp/p2\r\necho three > /tmp/p3\r")
        self.assertEqual([self.read(f"/tmp/p{n}") for n in (1, 2, 3)], ["one", "two", "three"])

    def test_keys_the_shell_does_not_use_never_swallow_the_next_one(self):
        for name, key in (("pageup", b"\x1b[5~"), ("f5", b"\x1b[15~"), ("shiftup", b"\x1b[1;2A"), ("esc", b"\x1b")):
            self.holder.send(b"ech")
            self.holder.send(key)
            self.holder.send(f"o ok > /tmp/{name}\r".encode())
            self.assertEqual(self.read(f"/tmp/{name}"), "ok", name)

    def test_a_wrapped_line_is_repainted_from_its_first_row(self):
        self.holder.resize_pty(20, 24)
        self.holder.send(b"echo abcdefghijklmnopqrstuvwxyz0123456789X > /tmp/wrap")
        drain(self.holder)
        self.holder.send(b"\x1b[D" * 12 + b"\x7f")   # back over " > /tmp/wrap", delete the X
        self.assertRegex(drain(self.holder), r"\x1b\[\d*A")
        self.holder.send(b"\r")
        self.assertEqual(self.read("/tmp/wrap"), "abcdefghijklmnopqrstuvwxyz0123456789")


@override_settings(CACHES=LOCMEM)
class ConsoleEditorTests(SimpleTestCase):
    """The consoles that run one command per request answer `vi` with the file and take the save as an action."""

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def edit(self, engine, slug, path, text, **extra):
        sid = str(uuid.uuid4())
        engine.get_state(sid, slug)
        opened = engine.apply_action(sid, "cli", {"line": f"vi {path}", **extra})
        self.assertEqual(opened["editor"]["tool"], "vim", opened)
        saved = engine.apply_action(sid, "editor_save", {"path": opened["editor"]["path"], "content": text, **extra})
        self.assertTrue(saved["ok"], saved)
        return engine.apply_action(sid, "cli", {"line": f"cat {path}", **extra})

    def test_gpu_node(self):
        self.assertIn("from vim", self.edit(gpu_engine, "gn-vram-oom-holder", "/opt/jobs/note.txt", "from vim\n")["output"])

    def test_docker_host(self):
        self.assertIn("from vim", self.edit(docker_engine, DOCKER_SLUGS[0], "/srv/app/note.txt", "from vim\n")["output"])

    def test_network_lab_resolver_file(self):
        slug = next(iter(NETLAB_FIX))
        sid = str(uuid.uuid4())
        state = netlab_engine.get_state(sid, slug)
        linux = next(d["name"] for d in state["devices"] if d["os"] != "ios")
        opened = netlab_engine.apply_action(sid, "cli", {"device": linux, "line": "vi /etc/resolv.conf"})
        self.assertEqual(opened["editor"]["path"], "/etc/resolv.conf", opened)
        payload = {"device": linux, "path": "/etc/resolv.conf", "content": "nameserver 10.9.9.9\n"}
        self.assertTrue(netlab_engine.apply_action(sid, "editor_save", payload)["ok"])
        again = netlab_engine.apply_action(sid, "cli", {"device": linux, "line": "vi /etc/resolv.conf"})
        self.assertIn("10.9.9.9", again["editor"]["content"])


class PlaygroundEditorTests(SimpleTestCase):
    def test_a_terminal_playground_edits_its_own_files(self):
        definition = {"slug": "editor-test", "kind": "terminal", "sim_type": "linux"}
        sid = str(uuid.uuid4())
        self.addCleanup(pg._SESSIONS.pop, sid, None)  # noqa: SLF001
        opened = pg.run_terminal(sid, definition, "vi /tmp/pg.txt")
        self.assertEqual(opened["editor"]["path"], "/tmp/pg.txt", opened)
        self.assertTrue(pg.run_editor(sid, definition, {"action": "write", "content": "from vim\n"})["ok"])
        self.assertIn("done", pg.run_editor(sid, definition, {"action": "finish"}))
        self.assertIn("from vim", pg.run_terminal(sid, definition, "cat /tmp/pg.txt")["output"])
