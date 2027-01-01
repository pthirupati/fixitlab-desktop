"""Lab shell and terminal backend: data stays data, blocks continue, completion, colour, history, reattach."""
import json
import re
import time
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from asgiref.sync import async_to_sync
from django.test import SimpleTestCase, override_settings

from apps.labs.provisioner.simulation import shell_term
from apps.labs.provisioner.simulation.shell import SimulationStreamHolder, register_sim_session, drop_sim_session, get_sim_session
from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "lab-shell-b1"}}
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def engine(slug="lx-unit-bad-execstart", sim="rhel"):
    return UnifiedSimulationEngine(slug, sim)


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


class ExpandedTextIsDataTests(SimpleTestCase):
    def setUp(self):
        self.sh = engine().shell
        self.sh.run("cd /tmp")

    def test_a_value_with_operators_is_not_run_as_syntax(self):
        for value in ("a | wc -l", "a > /tmp/made", "a ; echo no", "a && echo no", "a < /etc/passwd"):
            self.sh.run(f"v='{value}'")
            self.assertEqual(self.sh.run("echo $v").strip(), value)
            self.assertEqual(self.sh.run('echo "$v"').strip(), value)
            self.assertEqual(self.sh.run('echo "${v}" | cat').strip(), value)
        self.assertIsNone(self.sh.state.read_file("/tmp/made"))

    def test_quotes_and_backslashes_survive_expansion(self):
        self.sh.run("""v='say "hi" \\o/'""")
        self.assertEqual(self.sh.run('echo "$v"').strip(), 'say "hi" \\o/')

    def test_the_default_word_keeps_its_own_quoting(self):
        self.assertEqual(self.sh.run('echo ${nothing:-"two words"}').strip(), "two words")
        self.sh.run(': ${made:="a b"}')
        self.assertEqual(self.sh.state.env["made"], "a b")

    def test_command_output_is_not_run_as_syntax(self):
        self.sh.run("printf 'x | y > z\\n' > /tmp/line")
        self.assertEqual(self.sh.run("echo $(cat /tmp/line)").strip(), "x | y > z")

    def test_assignments_keep_the_plain_value(self):
        self.sh.run("a='p|q'")
        self.sh.run("b=$a")
        self.assertEqual(self.sh.state.env["b"], "p|q")
        self.sh.run("c=$(echo 'p|q')")
        self.assertEqual(self.sh.state.env["c"], "p|q")


class ContinuationTests(SimpleTestCase):
    def test_a_for_loop_typed_over_several_lines(self):
        h, send = typed(engine())
        self.assertTrue(send("for i in 1 2\r").endswith("> "))
        self.assertTrue(send("do\r").endswith("> "))
        self.assertTrue(send("echo item$i\r").endswith("> "))
        out = send("done\r")
        self.assertIn("item1\r\nitem2\r\n", out)
        self.assertIn("for i in 1 2; do echo item$i; done", shell_term.hist(h._shell))

    def test_if_and_case_wait_for_their_end(self):
        h, send = typed(engine())
        for line in ("if true; then", "echo yes"):
            self.assertTrue(send(line + "\r").endswith("> "))
        self.assertIn("yes\r\n", send("fi\r"))
        self.assertTrue(send("case x in\r").endswith("> "))
        send("x) echo matched ;;\r")
        self.assertIn("matched\r\n", send("esac\r"))


    def test_a_here_document_body_is_data_not_an_unfinished_block(self):
        h, send = typed(engine())
        send("cat > /tmp/s.sh <<'EOF'\r")
        for line in ("f() {", "  find . | while read -r x; do", "  echo 'it"):   # never closed: it is only text
            send(line + "\r")
        self.assertFalse(send("EOF\r").endswith("> "))
        self.assertIn("while read -r x; do", h._shell.state.read_file("/tmp/s.sh"))

    def test_every_script_lab_solution_can_be_written_with_one_here_document(self):
        from apps.labs.provisioner.simulation import linux_labs
        from apps.labs.provisioner.simulation.shell import _join_continuation

        scripts = {slug: lab.script for slug, lab in linux_labs.LABS.items() if lab.script}
        self.assertTrue(scripts)
        stuck = [slug for slug, spec in scripts.items()
                 if _join_continuation(f"cat > x <<'FXL_EOF'\n{spec.solution.rstrip(chr(10))}\nFXL_EOF") is None]
        self.assertEqual(stuck, [])


class CompletionTests(SimpleTestCase):
    def setUp(self):
        self.sh = engine().shell

    def words(self, line):
        return shell_term.complete(self.sh, line)[0]

    def test_subcommands(self):
        self.assertEqual(self.words("kubectl desc"), ["describe"])
        self.assertIn("deployments", self.words("kubectl get dep"))
        self.assertIn("status", self.words("kubectl rollout st"))
        self.assertIn("images", self.words("docker ima"))
        self.assertEqual(self.words("terraform state sh"), ["show"])
        self.assertIn("describe-instances", self.words("aws ec2 describe-ins"))
        self.assertIn("stash", self.words("git sta"))

    def test_files_still_complete_after_the_last_level(self):
        self.sh.run("touch /tmp/pod.yaml")
        self.assertIn("/tmp/pod.yaml", self.words("kubectl apply -f /tmp/po"))

    def test_the_list_uses_the_terminal_width(self):
        narrow = shell_term.tab_complete(self.sh, "kubectl get ", True, 30)["list"]
        wide = shell_term.tab_complete(self.sh, "kubectl get ", True, 160)["list"]
        self.assertGreater(len(narrow.split("\n")), len(wide.split("\n")))
        self.assertTrue(all(len(row) <= 30 for row in narrow.split("\n")))


@override_settings(CACHES=LOCMEM)
class PowerShellCompletionTests(SimpleTestCase):
    def test_cmdlets_parameters_and_paths(self):
        e = engine("win-service-recovery-actions", "windows")
        e.lab_session_id = str(uuid.uuid4())
        h, send = typed(e)
        self.assertTrue(h.prompt.startswith("PS "))
        self.assertIn("Get-Service", send("Get-Serv\t"))
        send("\x15")
        self.assertIn("-Name", send("Get-Service -Na\t"))
        send("\x15")
        self.assertIn("Users\\", send("Get-ChildItem C:\\Use\t"))


class GpuNodeLineTests(SimpleTestCase):
    def test_tab_and_history_expansion(self):
        lines = SimpleNamespace(state=SimpleNamespace(history=[]),
                                complete_line=lambda buf: (["nvidia-smi"], buf))
        ran = []
        h = SimulationStreamHolder(lambda line: ran.append(line) or "", prompt="root@gpu:~# ", completer=lines)
        h.send(b"nvidia-s\t\r")
        h.send(b"!!\r")
        self.assertEqual([x.strip() for x in ran], ["nvidia-smi", "nvidia-smi"])

    def test_the_gpu_node_completes_commands_and_paths(self):
        from apps.labs.provisioner.simulation_provisioner import _GpuNodeLines

        lines = _GpuNodeLines.__new__(_GpuNodeLines)
        lines._node = lambda: {"cwd": "/root", "fs": {"/etc/docker/daemon.json": {}}, "dirs": ["/opt"]}
        self.assertIn("nvidia-smi", lines.complete_line("nvidia-s")[0])
        self.assertEqual(lines.complete_line("cat /etc/dock")[0], ["/etc/docker/"])
        self.assertEqual(lines.complete_line("cat /op")[0], ["/opt/"])


class ColourTests(SimpleTestCase):
    def test_ls_and_grep_are_coloured_on_screen_only(self):
        e = engine()
        e.shell.run("mkdir /tmp/c && mkdir /tmp/c/sub && echo needle > /tmp/c/f")
        h, send = typed(e)
        self.assertIn("\x1b[01;34msub\x1b[0m", send("ls /tmp/c\r"))
        self.assertIn("\x1b[01;31mneedle\x1b[0m", send("grep needle /tmp/c/f\r"))
        self.assertNotIn("\x1b[01", send("ls /tmp/c | cat\r"))
        self.assertNotIn("\x1b[01", send("grep needle /tmp/c/f > /tmp/c/g\r"))
        self.assertEqual(e.shell.run("cat /tmp/c/g").strip(), "needle")
        self.assertNotIn("\x1b", e.shell.run("ls /tmp/c"))
        send("unalias ls\r")
        self.assertNotIn("\x1b[01", send("ls /tmp/c\r"))


class StartupFileTests(SimpleTestCase):
    def test_bashrc_sets_the_prompt_aliases_and_variables(self):
        e = engine()
        e.shell.state.write_file("/root/.bashrc", "export TEAM=ops\nPS1='\\u on \\h> '\nrm -rf /etc\n")
        h, send = typed(e)
        self.assertTrue(h.prompt.startswith("root on "))
        self.assertIn("ops\r\n", send("echo $TEAM\r"))
        self.assertTrue(e.shell.state.is_dir("/etc"))
        self.assertIn("echo", send("ech\t"))  # a custom prompt still completes

    def test_source_reads_a_file_into_this_shell(self):
        sh = engine().shell
        sh.run("echo 'export COLOUR=teal' > /tmp/env.sh")
        sh.run("source /tmp/env.sh")
        self.assertEqual(sh.run("echo $COLOUR").strip(), "teal")

    def test_history_file_is_read_and_written(self):
        e = engine()
        e.shell.state.__dict__.pop("history", None)
        e.shell.state.write_file("/root/.bash_history", "uptime\n")
        h, send = typed(e)
        self.assertIn("uptime", send("\x1b[A"))
        send("\x15echo kept\r")
        h.close()
        self.assertEqual(e.shell.state.read_file("/root/.bash_history"), "uptime\necho kept\n")


class FollowLogsTests(SimpleTestCase):
    def test_kubectl_logs_follow_holds_the_terminal(self):
        e = engine()
        log = ["first"]
        e.shell._extra_handlers.insert(0, lambda parts, line: "\n".join(log) if parts[:2] == ["kubectl", "logs"] else None)
        h, send = typed(e)
        self.assertIn("first", send("kubectl logs -f web\r"))
        log.append("second")
        self.assertIn("second\r\n", drain(h, 1.2))
        self.assertIn("^C", send("\x03"))
        self.assertIsNone(h._prog)


class ParsedLineTests(SimpleTestCase):
    def test_the_line_as_edited_is_what_is_reported_and_blocked(self):
        h, send = typed(engine())
        send("echo ab\x7fc\r")
        send("\x1b[A\r")
        self.assertEqual(list(h.submitted), ["echo ac", "echo ac"])
        h.command_guard = lambda line: "refused\r\n" if line.startswith("reboot") else None
        out = send("rebooX\x7ft\r")
        self.assertIn("refused", out)
        self.assertEqual(len(h.submitted), 2)

    def test_consumer_saves_the_parsed_line(self):
        from apps.terminal.consumers import TerminalConsumer

        h, _send = typed(engine())
        consumer = TerminalConsumer()
        consumer.raw_socket = h
        consumer.lab_session = MagicMock(id="s")
        consumer._save_command = AsyncMock()
        consumer._maybe_snapshot_simulation = AsyncMock()
        consumer._blocked_patterns = [(re.compile(r"(?:^|[;&|]\s*)reboot", re.I), "reboot")]
        for keys in ("lx\x7fs\r", "for i in 1\rdo\rreboot\rdone\r"):
            async_to_sync(consumer.receive)(json.dumps({"input": keys}))
        self.assertEqual([c.args[0] for c in consumer._save_command.await_args_list], ["ls"])
        self.assertIn("Command blocked", drain(h))


class ReattachTests(SimpleTestCase):
    def test_a_dropped_terminal_is_picked_up_where_it_was(self):
        from apps.terminal import consumers

        e = engine()
        sid = str(uuid.uuid4())
        register_sim_session(sid, "res", "rhel", {"engine": e})
        self.addCleanup(drop_sim_session, sid)
        h, send = typed(e)
        h._stream_key = "k"
        get_sim_session(sid)["streams"]["k"] = h
        send("echo half")
        old_queue = h._out_q
        consumers._park_stream((sid, "primary", 1), h, "k")
        self.assertEqual(old_queue.get_nowait(), b"")   # the old reader is woken, not left to eat new output
        held = consumers._claim_stream((sid, "primary", 1))
        self.assertIs(held, h)
        held.attach()
        self.assertIn("echo half", drain(h))
        self.assertIn("half\r\n", send("\r"))
        self.assertIsNone(consumers._claim_stream((sid, "primary", 1)))

    def test_the_consumer_parks_on_disconnect_and_resumes_without_a_new_shell(self):
        from apps.terminal import consumers

        e = engine()
        sid = str(uuid.uuid4())
        register_sim_session(sid, "res", "rhel", {"engine": e})
        self.addCleanup(drop_sim_session, sid)
        h, _send = typed(e)
        h._stream_key = "k"
        get_sim_session(sid)["streams"]["k"] = h

        def consumer():
            c = consumers.TerminalConsumer()
            c.lab_session = MagicMock(id=sid)
            c.provider_type = "simulation"
            c._maybe_snapshot_simulation = AsyncMock()
            c._save_command = AsyncMock()
            c._safe_send = AsyncMock(return_value=True)
            c._read_output_safe = AsyncMock()
            c._ping_loop = AsyncMock()
            return c

        first = consumer()
        first.raw_socket, first._sim_stream_key = h, "k"
        async_to_sync(first.disconnect)(1006)
        self.assertFalse(h._closed)
        second = consumer()
        held = consumers._claim_stream(second._park_key())
        self.assertIs(held, h)
        async_to_sync(second._resume)(held)
        self.assertIs(second.raw_socket, h)
        sent = [c.args[0] for c in second._safe_send.await_args_list]
        self.assertEqual(sent, [json.dumps({"type": "shell_ready"})])

    def test_an_unclaimed_stream_is_closed(self):
        from apps.terminal import consumers

        e = engine()
        sid = str(uuid.uuid4())
        register_sim_session(sid, "res", "rhel", {"engine": e})
        self.addCleanup(drop_sim_session, sid)
        h, _send = typed(e)
        get_sim_session(sid)["streams"]["k"] = h
        with patch.object(consumers, "STREAM_GRACE_SECONDS", 0.05):
            consumers._park_stream((sid, "primary", 1), h, "k")
            time.sleep(0.4)
        self.assertTrue(h._closed)
        self.assertNotIn("k", get_sim_session(sid)["streams"])


@override_settings(CACHES=LOCMEM)
class SocQuarantineTests(SimpleTestCase):
    def test_isolating_a_host_refuses_ssh_until_it_is_released(self):
        from apps.labs.provisioner.simulation.reachability import ssh_peer_allowed
        from apps.labs.provisioner.simulation.server_identity import sync_soc_assets

        sid = str(uuid.uuid4())
        asset = {"name": "ws-finance-07", "ip": "10.0.5.42", "quarantined": True}
        sync_soc_assets(sid, [asset])
        self.assertIn("refused", ssh_peer_allowed(host="ws-finance-07", session_id=sid)[1])
        sync_soc_assets(sid, [{**asset, "quarantined": False}])
        self.assertIsNone(ssh_peer_allowed(host="ws-finance-07", session_id=sid)[1])


NVIDIA_COMMANDS = [
    "nvidia-smi", "nvidia-smi -L", "nvidia-smi -q", "nvidia-smi -q -d MEMORY", "nvidia-smi -q -d TEMPERATURE", "nvidia-smi -q -d POWER",
    "nvidia-smi -q -d CLOCK", "nvidia-smi -q -d ECC", "nvidia-smi -q -d PERFORMANCE",
    "nvidia-smi --query-gpu=index,name,memory.used,temperature.gpu --format=csv",
    "nvidia-smi --query-compute-apps=gpu_uuid,pid,name,used_memory --format=csv", "nvidia-smi dmon -c 1", "nvidia-smi pmon -c 1",
    "nvidia-smi topo -m", "nvidia-smi nvlink --status", "nvidia-smi clocks", "nvidia-smi -lgc 1500,1800", "nvidia-smi -rgc",
    "nvidia-smi -pl 600", "nvidia-smi -pm 1", "nvidia-smi --query-accounted-apps=pid,name --format=csv",
    "cat /proc/driver/nvidia/version",
]
AMD_COMMANDS = [
    "rocm-smi", "rocm-smi --showtemp", "rocm-smi --showpower", "rocm-smi --showuse", "rocm-smi --showmeminfo vram", "rocm-smi --showclocks",
    "rocm-smi --showtopo", "rocm-smi --showproductname", "rocm-smi --showras", "rocm-smi --setperflevel high", "rocm-smi --reset",
    "amd-smi list", "amd-smi static", "amd-smi firmware", "amd-smi metric", "amd-smi monitor", "amd-smi process", "amd-smi bad-pages",
    "amd-smi ras", "amd-smi topology", "amd-smi xgmi", "amd-smi event", "amd-smi version",
    "cat /sys/class/drm/card0/device/pp_dpm_sclk", "cat /sys/class/drm/card0/device/pp_dpm_mclk",
    "cat /sys/class/drm/card0/device/power_dpm_state", "cat /sys/kernel/debug/dri/0/amdgpu_pm_info",
]


class GpuCommandListTests(SimpleTestCase):
    """The command list the SIM_EMULATOR_TODOS 186/187 entries refer to: each must answer on the lab terminal."""

    def check(self, slug, commands):
        sh = engine(slug, "gpu").shell
        bad = []
        for command in commands:
            out = str(sh.run(command))
            if not out.strip() and not re.search(r"-(lgc|rgc|pl|pm)\b|--set|--reset", command):
                bad.append((command, "no output"))
            elif re.search(r"command not found|No such file|not a valid|[Ii]nvalid|not recognized|unrecognized", out):
                bad.append((command, out[:80]))
        self.assertEqual(bad, [])

    def test_nvidia(self):
        self.check("gpu-unit-h100", NVIDIA_COMMANDS)

    def test_amd(self):
        self.check("gpu-unit-mi300x", AMD_COMMANDS)
