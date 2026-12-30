"""The AI platform on the GPU node: tokenization and memory sums are computed, mistakes are refused, the gateway answers
curl, and the three labs fail untouched, pass with the reference commands and not with shortcuts."""

import pathlib
import uuid

import yaml
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import gpu_engine as E
from apps.vmware_sim import gpu_shell as sh
from apps.vmware_sim import gpu_world as W
from apps.vmware_sim.ai_platform import objects as O
from apps.vmware_sim.gpu_labs import HONESTY, LABS
from tests.aiplat_fixes import CALL, FIXES, SOURCE

SCEN = pathlib.Path(__file__).resolve().parents[2] / "scenarios" / "ai-infra"
LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "aiplat"}}


def fresh(slug):
    S = W.base_world(slug)
    LABS.setup_lab(S, slug)
    W.clean_trace(S)
    return S


def play(S, lines):
    return [sh.run_line(S, line) for line in lines]


def passes(S, slug):
    return LABS.validate(S, slug)[0]


@override_settings(CACHES=LOCMEM)
class AiPlatformLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_each_lab_fails_untouched_and_passes_with_its_commands(self):
        for slug, lines in FIXES.items():
            with self.subTest(slug=slug):
                S = fresh(slug)
                self.assertFalse(passes(S, slug))
                self.assertFalse(LABS.task_results(S, slug)[-1]["done"])
                out = play(S, lines)
                ok, why = LABS.validate(S, slug)
                self.assertTrue(ok, f"{why}\n" + "\n".join(f"$ {c}\n{r['out']}" for c, r in zip(lines, out)))
                self.assertEqual(LABS.labs[slug]["limitations"][0], HONESTY)

    def test_scenario_files_match_the_registry_and_the_engine_serves_them(self):
        for slug in FIXES:
            with self.subTest(slug=slug):
                doc = yaml.safe_load((SCEN / slug / "scenario.yaml").read_text())
                self.assertEqual(doc["slug"], slug)
                self.assertEqual([s["task"] for s in doc["guided_mode"]["steps"]], [t[0] for t in LABS.labs[slug]["tasks"]])
                sid = str(uuid.uuid4())
                state = E.get_state(sid, slug)
                self.addCleanup(E.drop_session, sid)
                self.assertIn("deploys", state["platform"])
                self.assertFalse(E.validate_gpu_lab(sid, slug)[0])
                for line in FIXES[slug]:
                    self.assertTrue(E.apply_action(sid, "cli", {"line": line})["ok"])
                ok, why = E.validate_gpu_lab(sid, slug)
                self.assertTrue(ok, why)

    def test_training_refuses_bad_data_stale_tokens_and_too_little_memory(self):
        S = fresh("aip-lora-promote")
        self.assertIn("support.jsonl:5", play(S, ["aiplat tokenize support --max-length 1024"])[0]["out"])
        play(S, FIXES["aip-lora-promote"][2:4])
        self.assertIn("truncated", play(S, ["aiplat tokenize support --max-length 64"])[0]["out"])
        play(S, ["aiplat tokenize support --max-length 4096"])
        busy = play(S, ["aiplat train lora --data support --name a --gpu 0 --batch-size 8"])[0]
        self.assertEqual(busy["exit"], 1)
        self.assertIn("OutOfMemoryError", busy["out"])
        self.assertIn("OutOfMemoryError", play(S, ["aiplat train lora --data support --name b --gpu 4 --batch-size 64"])[0]["out"])
        self.assertIn("nan", play(S, ["aiplat train lora --data support --name c --gpu 4 --batch-size 4 --lr 0.01"])[0]["out"])
        play(S, ["echo '' >> /data/datasets/support.jsonl"])
        self.assertIn("changed since", play(S, ["aiplat train lora --data support --name d --gpu 4"])[0]["out"])

    def test_unknown_options_and_commands_are_refused(self):
        S = fresh("aip-autoscale")
        for line in ("aiplat frobnicate", "aiplat deploy scale chat --replicas 2 --force", "aiplat load chat --rps many --seconds 60",
                     "aiplat deploy autoscale chat --min 1 --max 8 --target-queue 10"):
            self.assertNotEqual(play(S, [line])[0]["exit"], 0, line)

    def test_the_lora_parameter_count_and_the_tokenizer_are_computed(self):
        self.assertEqual(O.LORA_PARAMS_PER_RANK * 16, 6_815_744)
        self.assertEqual(O.tokens("Reset the password, now."), ["Rese", "t", "the", "pass", "word", ",", "now", "."])

    def test_gateway_authenticates_limits_and_falls_back(self):
        S = fresh("aip-gateway-limits")
        play(S, [*FIXES["aip-gateway-limits"][3:7], SOURCE])
        self.assertIn('"served_by": "chat"', play(S, [CALL])[0]["out"])
        self.assertIn("401", play(S, ["curl -s localhost:4000/v1/chat/completions -d '{\"model\":\"support-chat\"}'"])[0]["out"])
        play(S, ["aiplat deploy scale chat --replicas 0"])
        self.assertIn('"served_by": "chat-small"', play(S, [CALL])[0]["out"])
        play(S, ["aiplat gateway key create tiny --rpm 2 -q"])
        state = O.platform(S)
        from apps.vmware_sim.ai_platform import gateway
        codes = [gateway.request(S, gateway.key_value(S, "tiny"), "support-chat")[0] for _ in range(3)]
        self.assertEqual(codes, [200, 200, 429])
        self.assertEqual(state["log"][-1]["status"], 429)

    def test_shortcuts_do_not_pass(self):
        lora = FIXES["aip-lora-promote"]
        cases = {
            # throwing the broken records away
            "aip-lora-promote": [lora[0], "sed -i '/reset steps\\.\"$/d' /data/datasets/support.jsonl",
                                 "sed -i '/\"answer\":/d' /data/datasets/support.jsonl", *lora[4:]],
            # a fixed replica count instead of autoscaling
            "aip-autoscale": ["aiplat load chat --rps 12 --seconds 120", "aiplat deploy scale chat --replicas 4",
                              "aiplat load chat --rps 12 --seconds 180", "aiplat load chat --rps 2 --seconds 300"],
            # raising the shared key instead of separating the clients
            "aip-gateway-limits": [*FIXES["aip-gateway-limits"][:4], SOURCE, CALL],
        }
        for slug, lines in cases.items():
            with self.subTest(slug=slug):
                S = fresh(slug)
                play(S, lines)
                self.assertFalse(passes(S, slug))
        S = fresh("aip-autoscale")  # a queue target so large it reacts too late
        play(S, [line.replace("--target-queue 10", "--target-queue 400") for line in FIXES["aip-autoscale"]])
        self.assertFalse(passes(S, "aip-autoscale"))
