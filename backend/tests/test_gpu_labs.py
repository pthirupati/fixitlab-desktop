"""Graded GPU-node (gn-*) and AI-infrastructure (inf-*) labs: each is graded on the modelled node's state, cannot be passed by a shortcut, by
the diagnosis alone, by another lab's fix, or by a partial fix, and every control its fix uses exists in the console (typed command line, Files tab)."""

import pathlib
import re
import sys
import uuid

import yaml
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from tests.composite_labs import composites
from apps.vmware_sim import gpu_engine as E
from apps.vmware_sim import gpu_shell as sh
from apps.vmware_sim import gpu_world as W
from apps.vmware_sim.gpu_labs import HONESTY, LABS
from tests.gpu_lab_fixes import ALT, COLLATERAL, FIXES, SHORTCUTS

ROOT = pathlib.Path(__file__).resolve().parents[2]
LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "gpu-labs"}}
SLUGS = sorted(FIXES)

# Indices of documented-fix commands that do not change what the grader reads (a second look at the same evidence, a repeated restart,
# a final re-check of state the graders already read). Every other command of every fix is required.
OPTIONAL = {
    "gn-driver-cuda-too-old": {0, 2, 4, 9}, "gn-k8s-gpu-not-advertised": {1, 6}, "gn-vram-oom-holder": {0}, "gn-ecc-pending-retirement": {2},
    "gn-xid79-drain-cycle": {4}, "gn-power-cap-persistent": {2}, "gn-thermal-gpu5-airflow": {0}, "gn-nvlink-fabric-link": {0, 1, 5},
    "gn-nccl-env-multigpu": {1}, "gn-dcgm-exporter-scrape": {4, 6, 10}, "inf-vllm-kv-cache-too-small": {4}, "inf-model-path-permissions": {0, 1, 3, 4},
    "inf-k8s-startup-probe": {0, 5}, "inf-quantization-mismatch": {1, 4}, "inf-triton-dynamic-batching": {3}, "inf-triton-model-repo-ready": {6},
    "inf-vllm-gpu-util-startup": {2},
}


def fresh(slug):
    S = W.base_world(slug)
    LABS.setup_lab(S, slug)
    W.clean_trace(S)
    return S


def play(slug, cmds, S=None):
    S = S or fresh(slug)
    for c in cmds:
        sh.run_line(S, c)
    return S


def verdict(S, slug):
    return LABS.validate(S, slug)


class RegistryTests(SimpleTestCase):
    def test_there_are_22_labs_with_three_or_more_tasks_and_honest_limitations(self):
        LABS._load()
        practice = [s for s in LABS.labs if not s.startswith(("gn-", "inf-"))]
        self.assertEqual(sorted(set(LABS.labs) - composites("gpu") - set(practice)), SLUGS)
        self.assertEqual(len([s for s in SLUGS if s.startswith("gn-")]), 12)
        self.assertEqual(len([s for s in SLUGS if s.startswith("inf-")]), 10)
        for slug, lab in ((s, LABS.labs[s]) for s in SLUGS):
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertGreaterEqual(len(lab["constraints"]), 2, slug)
            self.assertEqual(lab["limitations"][0], HONESTY, slug)
            self.assertIn("No GPU exists behind this lab", lab["limitations"][0])

    def test_every_task_has_a_hint_and_text(self):
        for slug, lab in LABS.labs.items():
            for tid, text, hint, _ in lab["tasks"]:
                self.assertTrue(text and hint, (slug, tid))


class LabBehaviourTests(SimpleTestCase):
    def test_untouched_fails_with_a_reason_and_the_last_task_is_open(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                S = fresh(slug)
                ok, why = verdict(S, slug)
                self.assertFalse(ok)
                self.assertTrue(why)
                tasks = LABS.task_results(S, slug)
                self.assertFalse(tasks[-1]["done"], f"{slug}: last task is vacuously true")
                self.assertFalse(all(t["done"] for t in tasks))

    def test_documented_fix_passes(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                S = play(slug, FIXES[slug])
                ok, why = verdict(S, slug)
                self.assertTrue(ok, f"{slug}: {why}")
                self.assertTrue(all(t["done"] for t in LABS.task_results(S, slug)))

    def test_alternative_valid_fixes_pass(self):
        for slug, cmds in ALT.items():
            with self.subTest(slug=slug):
                ok, why = verdict(play(slug, cmds), slug)
                if slug != "gn-driver-cuda-too-old":  # that one is covered below: the reboot path still needs the diagnosis steps
                    self.assertTrue(ok, f"{slug}: {why}")
        # a reboot after the package install is also a fix, but the diagnosis (reproduce + compare) is still required
        S = play("gn-driver-cuda-too-old", ["docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi", "nvidia-smi"] + ALT["gn-driver-cuda-too-old"])
        self.assertTrue(verdict(S, "gn-driver-cuda-too-old")[0])

    def test_dropping_any_essential_step_fails(self):
        for slug in SLUGS:
            cmds = FIXES[slug]
            for i, c in enumerate(cmds):
                if i in OPTIONAL.get(slug, set()):
                    continue
                with self.subTest(slug=slug, dropped=c[:60]):
                    ok, _ = verdict(play(slug, cmds[:i] + cmds[i + 1:]), slug)
                    self.assertFalse(ok, f"{slug} passes without: {c}")

    def test_tasks_flip_progressively_and_the_last_task_comes_late(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                S = fresh(slug)
                done_counts, last_done_at = [], None
                for i, c in enumerate(FIXES[slug]):
                    sh.run_line(S, c)
                    ts = LABS.task_results(S, slug)
                    done_counts.append(sum(t["done"] for t in ts))
                    if ts[-1]["done"] and last_done_at is None:
                        last_done_at = i
                self.assertGreaterEqual(len(set(done_counts)), 3, f"{slug}: tasks do not flip progressively {done_counts}")
                self.assertIsNotNone(last_done_at)
                self.assertGreaterEqual(last_done_at, len(FIXES[slug]) // 2, f"{slug}: the last task is done too early")

    def test_no_other_labs_fix_passes_a_lab(self):
        for a in SLUGS:
            for b in SLUGS:
                if a == b:
                    continue
                with self.subTest(fix=a, lab=b):
                    ok, _ = verdict(play(b, FIXES[a]), b)
                    self.assertFalse(ok, f"{a}'s fix passes {b}")

    def test_shortcuts_without_diagnosis_fail(self):
        for slug, shorts in SHORTCUTS.items():
            for cmds in shorts:
                with self.subTest(slug=slug, shortcut=cmds[0][:60]):
                    ok, _ = verdict(play(slug, cmds), slug)
                    self.assertFalse(ok, f"{slug}: shortcut {cmds} passes")

    def test_collateral_damage_after_the_fix_fails(self):
        for slug, scenarios in COLLATERAL.items():
            for extra in scenarios:
                with self.subTest(slug=slug, damage=extra[0][:60]):
                    ok, why = verdict(play(slug, FIXES[slug] + extra), slug)
                    self.assertFalse(ok, f"{slug}: {extra} left the lab passing")
                    self.assertTrue(why)

    def test_every_lab_has_a_collateral_check(self):
        self.assertEqual(sorted(COLLATERAL), SLUGS)
        self.assertEqual(sorted(SHORTCUTS), SLUGS)

    def test_marker_strings_do_not_pass_anything(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                S = fresh(slug)
                for path in list(S["fs"])[:60]:
                    sh.run_line(S, f"echo FIXED-OK >> {path}")
                self.assertFalse(verdict(S, slug)[0])


class ModelFidelityTests(SimpleTestCase):
    """Commands answer with the real tools' grammar, and the model is deterministic."""

    def test_nvidia_smi_table_query_and_modes(self):
        S = fresh("gn-vram-oom-holder")
        table = sh.run_line(S, "nvidia-smi")["out"]
        self.assertIn("NVIDIA-SMI 535.129.03", table)
        self.assertIn("CUDA Version: 12.2", table)
        self.assertIn("Processes:", table)
        csv = sh.run_line(S, "nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader,nounits -i 0")["out"]
        self.assertEqual(csv.split(", ")[0], "0")
        hdr = sh.run_line(S, "nvidia-smi --query-gpu=index,power.draw,memory.used --format=csv")["out"].splitlines()[0]
        self.assertEqual(hdr, "index, power.draw [W], memory.used [MiB]")
        bad = sh.run_line(S, "nvidia-smi --query-gpu=nonsense --format=csv")
        self.assertNotEqual(bad["exit"], 0)
        dm = sh.run_line(S, "nvidia-smi dmon -c 1")["out"].splitlines()
        self.assertTrue(dm[0].startswith("# gpu"))
        self.assertEqual(len(dm), 2 + 8)
        pl = sh.run_line(S, "nvidia-smi -i 0 -pl 50")
        self.assertNotEqual(pl["exit"], 0)
        self.assertIn("is not a valid power limit which should be between 100 W and 400 W", pl["out"])

    def test_nvidia_smi_table_is_aligned(self):
        for slug in ("gn-vram-oom-holder", "gn-mig-partition", "gn-nvlink-fabric-link"):
            out = sh.run_line(fresh(slug), "nvidia-smi")["out"].splitlines()
            self.assertEqual({len(ln) for ln in out if ln.startswith(("|", "+"))}, {89}, slug)

    def test_same_inputs_give_the_same_numbers(self):
        a = sh.run_line(fresh("gn-thermal-gpu5-airflow"), "nvidia-smi --query-gpu=index,temperature.gpu,power.draw --format=csv")["out"]
        b = sh.run_line(fresh("gn-thermal-gpu5-airflow"), "nvidia-smi --query-gpu=index,temperature.gpu,power.draw --format=csv")["out"]
        self.assertEqual(a, b)

    def test_driver_states(self):
        S = fresh("gn-driver-cuda-too-old")
        sh.run_line(S, "apt-get install -y nvidia-driver-550-server")
        out = sh.run_line(S, "nvidia-smi")
        self.assertEqual(out["exit"], 18)
        self.assertIn("Driver/library version mismatch", out["out"])
        S2 = fresh("gn-driver-cuda-too-old")
        sh.run_line(S2, "systemctl stop dcgm-exporter nvidia-dcgm nvidia-persistenced nvidia-fabricmanager")
        sh.run_line(S2, "rmmod nvidia_drm nvidia_modeset nvidia_uvm nvidia")
        self.assertIn("couldn't communicate with the NVIDIA driver", sh.run_line(S2, "nvidia-smi")["out"])
        self.assertIn("is in use by", sh.run_line(fresh("gn-driver-cuda-too-old"), "rmmod nvidia")["out"])

    def test_container_requirement_error_is_the_documented_one(self):
        S = fresh("gn-driver-cuda-too-old")
        out = sh.run_line(S, "docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi")
        self.assertEqual(out["exit"], 125)
        self.assertIn("requirement error: unsatisfied condition: cuda>=12.4", out["out"])
        S = fresh("gn-docker-nvidia-runtime")
        out = sh.run_line(S, "docker run --rm --gpus all nvidia/cuda:12.2.2-base-ubuntu22.04 nvidia-smi")
        self.assertIn('could not select device driver "" with capabilities: [[gpu]]', out["out"])

    def test_xid_catalog_matches_nvidia(self):
        from apps.vmware_sim.gpu_model import XID_CATALOG
        self.assertEqual(XID_CATALOG[79][0], "GPU has fallen off the bus")
        self.assertEqual(XID_CATALOG[48][0], "Double Bit ECC Error")
        self.assertEqual(XID_CATALOG[31][0], "GPU memory page fault")
        self.assertEqual(XID_CATALOG[63][0], "GPU memory remapping event")
        self.assertEqual(XID_CATALOG[95][1], "RESET_GPU")
        S = fresh("gn-xid79-drain-cycle")
        log = sh.run_line(S, "dmesg | grep -i xid")["out"]
        for n in (31, 63, 79):
            self.assertRegex(log, rf"\): {n},")

    def test_mig_profiles_and_slice_accounting(self):
        S = fresh("gn-mig-partition")
        sh.run_line(S, "kill $(pgrep -f reindex)")
        sh.run_line(S, "systemctl stop dcgm-exporter nvidia-dcgm nvidia-persistenced")
        self.assertIn("Enabled MIG Mode", sh.run_line(S, "nvidia-smi -i 0 -mig 1")["out"])
        out = sh.run_line(S, "nvidia-smi mig -i 0 -cgi 0 -C")["out"]
        self.assertIn("using profile MIG 7g.80gb (ID  0)", out)
        over = sh.run_line(S, "nvidia-smi mig -i 0 -cgi 19 -C")
        self.assertNotEqual(over["exit"], 0)
        self.assertIn("Insufficient Resources", over["out"])
        self.assertIn("Successfully destroyed", sh.run_line(S, "nvidia-smi mig -i 0 -dci")["out"])
        self.assertIn("Successfully destroyed GPU instance", sh.run_line(S, "nvidia-smi mig -i 0 -dgi")["out"])

    def test_systemd_daemon_reload_semantics(self):
        S = fresh("gn-power-cap-persistent")
        sh.run_line(S, "sed -i 's/-pl 450/-pl 700/' /etc/systemd/system/gpu-power.service")
        out = sh.run_line(S, "systemctl restart gpu-power")["out"]
        self.assertIn("changed on disk. Run 'systemctl daemon-reload'", out)
        self.assertIn("450", sh.run_line(S, "nvidia-smi --query-gpu=power.limit --format=csv,noheader,nounits -i 0")["out"])
        sh.run_line(S, "systemctl daemon-reload")
        sh.run_line(S, "systemctl restart gpu-power")
        self.assertIn("700", sh.run_line(S, "nvidia-smi --query-gpu=power.limit --format=csv,noheader,nounits -i 0")["out"])

    def test_vllm_errors_use_vllms_wording(self):
        S = fresh("inf-vllm-kv-cache-too-small")
        j = sh.run_line(S, "journalctl -u vllm")["out"]
        self.assertRegex(j, r"The model's max seq len \(131072\) is larger than the maximum number of tokens that can be stored in KV cache \(\d+\)")
        S = fresh("inf-vllm-tp-heads")
        self.assertIn("Total number of attention heads (64) must be divisible by tensor parallel size (6).", sh.run_line(S, "journalctl -u vllm")["out"])
        S = fresh("inf-quantization-mismatch")
        self.assertIn("Cannot find the config file for awq", sh.run_line(S, "journalctl -u vllm")["out"])
        S = fresh("inf-vllm-gpu-util-startup")
        self.assertRegex(sh.run_line(S, "journalctl -u vllm")["out"], r"Free memory on device \(\d+\.\d+/79\.65 GiB\) on startup is less than desired GPU memory utilization \(0\.9, 71\.6\d GiB\)")

    def test_kv_arithmetic(self):
        from apps.vmware_sim import gpu_serving as sv
        S = fresh("inf-vllm-kv-cache-too-small")
        sh.run_line(S, "sed -i 's/MAX_MODEL_LEN=131072/MAX_MODEL_LEN=32768/' /etc/vllm/vllm.env")
        sh.run_line(S, "sed -i 's/GPU_MEM_UTIL=0.90/GPU_MEM_UTIL=0.95/' /etc/vllm/vllm.env")
        sh.run_line(S, "systemctl restart vllm")
        kv = S["serving"]["vllm"]["run"]["kv_tokens"]
        # 0.95 x 79.65 GiB - 65.7 GiB weights/GPU - 3.87 GiB activation peak, at 163840 bytes of KV per token per GPU (TP2, 8 KV heads)
        expect = int((0.95 * 81559 / 1024 - 70.55e9 * 2 / 2 ** 30 / 2 - (1 + 8192 * 0.00035)) * 2 ** 30 / 163840)
        self.assertEqual(kv, expect)
        self.assertEqual(sv.MODELS["meta-llama/Llama-3.1-70B-Instruct"]["heads"], 64)

    def test_nccl_numbers_follow_the_environment(self):
        S = fresh("gn-nccl-env-multigpu")
        bad = sh.run_line(S, "mpirun -np 2 -H gpu-node-07,gpu-node-08 all_reduce_perf -b 8 -e 1G -f 2 -g 8")["out"]
        self.assertIn("no socket interface found (NCCL_SOCKET_IFNAME=eth9)", bad)
        sh.run_line(S, "exec bash -l")
        S["env"].update({"NCCL_P2P_DISABLE": "0", "NCCL_IB_DISABLE": "0", "NCCL_SOCKET_IFNAME": "enp1s0f0"})
        good = sh.run_line(S, "mpirun -np 2 -H gpu-node-07,gpu-node-08 all_reduce_perf -b 8 -e 1G -f 2 -g 8")["out"]
        self.assertIn("Avg bus bandwidth", good)
        self.assertGreaterEqual(S["nccl"]["last"]["bus"], 150)


class EngineTests(SimpleTestCase):
    """The cache-backed session engine the HTTP views and the provisioner use."""

    def setUp(self):
        self.addCleanup(cache.clear)

    @override_settings(CACHES=LOCMEM)
    def test_state_cli_and_files_round_trip_and_flag_the_numbers_as_modelled(self):
        cache.clear()
        sid = str(uuid.uuid4())
        st = E.get_state(sid, "gn-vram-oom-holder")
        self.assertTrue(st["modelled"])
        self.assertIn("No GPU exists", st["limitations"][0])
        self.assertEqual(st["lab"]["total"], 3)
        self.assertEqual(len(st["node"]["gpus"]), 8)
        r = E.apply_action(sid, "cli", {"line": "kill 3377"})
        self.assertTrue(r["ok"])
        self.assertEqual(E.lab_task_results(sid, "gn-vram-oom-holder")[1]["done"], True)
        w = E.apply_action(sid, "write_file", {"path": "/opt/jobs/note.txt", "content": "x"})
        self.assertTrue(w["ok"])
        self.assertIn("/opt/jobs/note.txt", E.get_state(sid, "gn-vram-oom-holder")["files"])
        self.assertFalse(E.apply_action(sid, "write_file", {"path": "/proc/sys/x", "content": "x"})["ok"])

    @override_settings(CACHES=LOCMEM)
    def test_one_click_fix_actions_are_refused(self):
        cache.clear()
        sid = str(uuid.uuid4())
        E.get_state(sid, "gn-ecc-pending-retirement")
        for action in ("fix", "clear_failure", "inject_failure", "reset_gpu", "set_state", "heal"):
            res = E.apply_action(sid, action, {})
            self.assertFalse(res["ok"], action)
            self.assertIn("graded on the real state", res["error"])

    @override_settings(CACHES=LOCMEM)
    def test_unknown_slug_has_no_session_and_no_validation(self):
        cache.clear()
        with self.assertRaises(KeyError):
            E.get_state(str(uuid.uuid4()), "gpu-oom")
        self.assertEqual(E.validate_gpu_lab(str(uuid.uuid4()), "gpu-oom"), (False, "NO_VALIDATION_SCRIPT"))

    @override_settings(CACHES=LOCMEM)
    def test_task_validation_per_task(self):
        cache.clear()
        sid = str(uuid.uuid4())
        E.get_state(sid, "gn-vram-oom-holder")
        self.assertFalse(E.validate_gpu_task(sid, "gn-vram-oom-holder", "free")[0])
        E.apply_action(sid, "cli", {"line": "kill 3377"})
        self.assertTrue(E.validate_gpu_task(sid, "gn-vram-oom-holder", "free")[0])
        self.assertEqual(E.validate_gpu_task(sid, "gn-vram-oom-holder", "nope")[0], False)


class FrontendWiringTests(SimpleTestCase):
    def test_every_engine_action_has_a_frontend_caller(self):
        api = (ROOT / "frontend" / "src" / "api" / "gpu.js").read_text()
        for action in ("cli", "write_file"):
            self.assertIn(f"'{action}'", api)
        ui = (ROOT / "frontend" / "src" / "components" / "gpu" / "GpuConsole.jsx").read_text()
        self.assertIn("gpuApi.cli(", ui)
        self.assertIn("gpuApi.writeFile(", ui)
        self.assertIn('testPrefix="gpu"', ui)
        self.assertIn("SimLabTasksPanel", ui)

    def test_console_is_routed_for_gn_and_inf_labs_and_the_yaml_console_key(self):
        runner = (ROOT / "frontend" / "src" / "utils" / "labSurface.js").read_text(encoding="utf-8")
        self.assertIn("isGpuLab", runner)
        self.assertIn("(gn|inf)-", runner)
        self.assertIn("gpu: LazyGpuConsole", (ROOT / "frontend" / "src" / "components" / "lab" / "labSimLoader.js").read_text())
        self.assertIn("gpu: 'gpu'", (ROOT / "frontend" / "src" / "utils" / "scenarioConsoles.js").read_text())


class ScenarioFilesTests(SimpleTestCase):
    def load(self, slug):
        tech = "gpu" if slug.startswith("gn-") else "ai-infra"
        d = ROOT / "scenarios" / tech / slug
        return yaml.safe_load((d / "scenario.yaml").read_text()), d

    def test_each_lab_has_scenario_yaml_guided_steps_for_every_task_and_five_progressive_hints(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                y, d = self.load(slug)
                self.assertEqual(y["slug"], slug)
                self.assertEqual(y["simulation_type"], "gpu")
                self.assertIn("gpu", y["consoles"])
                self.assertNotIn("is_active", y)
                self.assertGreaterEqual(len(y["objectives"]), 3)
                self.assertEqual([s["task"] for s in y["guided_mode"]["steps"]], [t[0] for t in LABS.labs[slug]["tasks"]])
                costs = [h["cost"] for h in y["hints"]]
                self.assertEqual(len(costs), 5)
                self.assertEqual(costs, sorted(costs))
                self.assertEqual(y["limitations"][0], HONESTY)
                self.assertIn("exit 0", (d / "check.sh").read_text())
                self.assertEqual(y["technology"], "gpu" if slug.startswith("gn-") else "ai-infra")

    def test_hints_never_contain_the_marker_trick(self):
        for slug in SLUGS:
            y, _ = self.load(slug)
            self.assertNotRegex(yaml.safe_dump(y), r"FIXED-OK")


class RetiredCloneTests(SimpleTestCase):
    """Every active scenario of the two technologies that is graded by the generic shell must be sound: not gameable, and checking its title."""

    def test_retired_scenarios_carry_a_reason_and_keep_their_content(self):
        n = 0
        for tech in ("gpu", "ai-infra"):
            for f in (ROOT / "scenarios" / tech).glob("*/scenario.yaml"):
                y = yaml.safe_load(f.read_text())
                if y.get("is_active") is False:
                    n += 1
                    self.assertTrue(y.get("retired_reason"), f)
                    self.assertTrue(y.get("description") and y.get("hints"), f"{f}: content must be kept")
        self.assertEqual(n, 0)
        self.assertGreaterEqual(len(composites("gpu") | composites("code")), 200)

    def test_no_active_generic_shell_gpu_lab_is_marker_gameable(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import gpu_lab_audit as audit
        rows = [(t, s, d, c) for t, s, d, a, c in audit.load(("gpu", "ai-infra"), include_retired=False)
                if (d.get("simulation_type") or "generic") in ("gpu", "generic") and not LABS.has_lab(s)]
        for tech, slug, data, check in rows:
            with self.subTest(slug=slug):
                res = audit._gpu_probe((slug, check))
                self.assertFalse(res["marker_gameable"], slug)
                self.assertFalse(res["untouched"], slug)
                self.assertEqual(res["grader_kind"], "check.sh-commands")

    def test_audit_script_reproduces_the_rule_counts(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import gpu_lab_audit as audit
        self.assertEqual(audit.verdict({"untouched": False, "marker_gameable": True, "mismatch": False, "dead": False, "grader_kind": "x"}), "marker")
        self.assertEqual(audit.verdict({"untouched": True, "marker_gameable": False, "mismatch": False, "dead": False, "grader_kind": "x"}), "untouched")
        self.assertEqual(audit.verdict({"untouched": False, "marker_gameable": False, "mismatch": True, "dead": False, "grader_kind": "x"}), "mismatch")
        self.assertEqual(audit.verdict({"untouched": False, "marker_gameable": False, "mismatch": False, "dead": False, "grader_kind": "x"}), "sound")
        self.assertEqual(audit.topics_of("academy-gpu-004-troubleshoot-mig", "t"), {"mig"})
