"""AI application labs: the learner's Python really runs in the coding sandbox, simulated serving and training follow from
the manifest, and every lab fails untouched and passes after its solution."""
import pathlib
import uuid

import yaml
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import k8s_ai_files as F
from apps.vmware_sim import k8s_aiwork, k8s_apprun
from apps.vmware_sim import k8s_engine as ke
from apps.vmware_sim import k8s_labs as kl
from apps.vmware_sim import k8s_labs_ai as ai

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "k8s-labs-ai"}}
ROOT = pathlib.Path(__file__).resolve().parents[2]

AGENT, SERVE, TRAIN, DIST, RAG = (
    "k8s-ai-agent-tool-loop", "k8s-ai-serving-gpu-oom", "k8s-ai-training-job-fails", "k8s-ai-distributed-rendezvous",
    "k8s-ai-rag-wrong-context")
SLUGS = [AGENT, SERVE, TRAIN, DIST, RAG]
REG = "registry.local:5000"


def _ship(image, folder, deployment):
    return [f"docker build -t {REG}/{image}:v2 {folder} && docker push {REG}/{image}:v2",
            f"kubectl set image deployment/{deployment} {deployment}={REG}/{image}:v2"]


_SERVING_FIXED = ai._SERVE_YAML.replace("value: fp16", "value: int8").replace("nvidia.com/gpu: 1", "nvidia.com/gpu: 2")
_JOB_FIXED = ai._JOB_YAML.replace('value: "32"', 'value: "8"').replace("nvidia.com/gpu: 2", """nvidia.com/gpu: 4
        volumeMounts:
        - {name: ckpt, mountPath: /checkpoints}
      volumes:
      - name: ckpt
        persistentVolumeClaim: {claimName: checkpoints}""")
_DIST_FIXED = """apiVersion: v1
kind: Service
metadata:
  name: pretrain-rendezvous
spec:
  clusterIP: None
  selector: {job-name: pretrain}
  ports:
  - port: 29500
---
""" + ai._DIST_YAML.replace("parallelism: 1", "parallelism: 2").replace("completions: 1", "completions: 2")

# A step is a terminal line, or ("write", path, text): what the learner saves in the editor.
FIX = {
    AGENT: ["kubectl logs deploy/agent", "kubectl set env deployment/agent MODEL_URL=http://llm:8000",
            ("write", "ai-agent/app.py", F.AGENT_APP), *_ship("agent", "ai-agent", "agent")],
    SERVE: ["kubectl logs deploy/llm", ("write", "serving/llm.yaml", _SERVING_FIXED), "kubectl apply -f serving/"],
    TRAIN: ["kubectl logs job/finetune", ("write", "training/finetune.yaml", _JOB_FIXED), "kubectl delete job finetune",
            "kubectl apply -f training/"],
    DIST: ["kubectl logs job/pretrain", ("write", "training/pretrain.yaml", _DIST_FIXED), "kubectl delete job pretrain",
           "kubectl apply -f training/"],
    RAG: ["kubectl logs deploy/handbook", ("write", "rag-app/app.py", F.RAG_APP), *_ship("handbook", "rag-app", "handbook")],
}


@override_settings(CACHES=LOCMEM_CACHE)
class K8sAiLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        ke.get_state(sid, slug)
        return sid

    def run_cmds(self, sid, steps):
        for step in steps:
            if isinstance(step, tuple):
                res = ke.apply_action(sid, "save_manifest", {"name": step[1], "text": step[2]})
                self.assertTrue(res["ok"], res)
            else:
                res = ke.run_command(sid, step)
                self.assertEqual(res["exit_code"], 0, f"{step!r} failed: {res['output']}")

    def output(self, sid, line):
        return ke.run_command(sid, line)["output"]

    def browse(self, sid, url, **extra):
        res = ke.apply_action(sid, "http_request", {"url": url, **extra})
        self.assertTrue(res["ok"], res)
        return res["page"]

    def test_each_lab_fails_untouched_and_passes_after_its_solution(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                passed, message = ke.validate_k8s_lab(sid, slug)
                self.assertFalse(passed, message)
                self.assertFalse(ke.lab_task_results(sid, slug)[-1]["done"])
                self.run_cmds(sid, FIX[slug])
                passed, message = ke.validate_k8s_lab(sid, slug)
                self.assertTrue(passed, f"{message}: {ke.lab_task_results(sid, slug)}")

    def test_the_agent_lab_symptoms_change_as_each_fault_is_fixed(self):
        sid = self.start(AGENT)
        address = next(s for s in ke.get_state(sid, AGENT)["cluster"]["services"] if s["name"] == "agent")["externalIP"]
        self.assertTrue(ke.get_state(sid, AGENT)["lab_browser"])
        page = self.browse(sid, f"http://{address}/ask?q=What%20is%206%20*%207")
        self.assertEqual(page["status"], 502, page)
        self.assertIn("Name or service not known", self.output(sid, "kubectl logs deploy/agent"))
        self.run_cmds(sid, ["kubectl set env deployment/agent MODEL_URL=http://llm:8000"])
        self.assertIn("None", self.browse(sid, f"http://{address}/ask?q=What%20is%206%20*%207")["body"])
        self.run_cmds(sid, FIX[AGENT][2:])
        self.assertIn("42", self.browse(sid, f"http://{address}/ask?q=What%20is%206%20*%207")["body"])
        self.assertIn("tool calculator", self.output(sid, "kubectl logs deploy/agent"))
        self.assertIn("POST /v1/chat/completions 200", self.output(sid, "kubectl logs deploy/llm"))

    def test_a_network_policy_cuts_the_agent_off_from_the_model(self):
        sid = self.start(AGENT)
        self.run_cmds(sid, FIX[AGENT])
        deny = ("apiVersion: networking.k8s.io/v1\nkind: NetworkPolicy\nmetadata: {name: lock}\n"
                "spec:\n  podSelector: {matchLabels: {app: llm}}\n  policyTypes: [Ingress]\n")
        self.run_cmds(sid, [("write", "lock.yaml", deny), "kubectl apply -f lock.yaml"])
        self.assertFalse(ke.validate_k8s_lab(sid, AGENT)[0])

    def test_hard_coded_answers_do_not_pass(self):
        sid = self.start(AGENT)
        cheat = F.AGENT_APP.replace("self.reply(200, \"text/plain\", f\"{run_agent(question)}\\n\")",
                                    "self.reply(200, \"text/plain\", \"9193\\n\")")
        self.assertNotEqual(cheat, F.AGENT_APP)
        self.run_cmds(sid, ["kubectl logs deploy/agent", "kubectl set env deployment/agent MODEL_URL=http://llm:8000",
                            ("write", "ai-agent/app.py", cheat), *_ship("agent", "ai-agent", "agent")])
        self.assertFalse(ke.validate_k8s_lab(sid, AGENT)[0])

    def test_a_program_that_raises_crash_loops_with_its_traceback(self):
        sid = self.start(AGENT)
        self.run_cmds(sid, [("write", "ai-agent/app.py", "raise RuntimeError('boom at start')\n"),
                            *_ship("agent", "ai-agent", "agent")])
        pods = self.output(sid, "kubectl get pods")
        self.assertIn("CrashLoopBackOff", pods)
        name = next(line.split()[0] for line in pods.splitlines() if line.startswith("agent-") and "CrashLoop" in line)
        self.assertIn("boom at start", self.output(sid, f"kubectl logs {name}"))

    def test_curl_can_post_to_the_model_server(self):
        sid = self.start(AGENT)
        out = self.output(sid, "kubectl exec deploy/toolbox -- curl -s http://llm:8000/v1/chat/completions "
                               "-d '{\"messages\":[{\"role\":\"user\",\"content\":\"hello\"}]}'")
        self.assertIn("chat.completion", out)

    def test_nvidia_smi_shows_the_memory_the_served_model_needs(self):
        sid = self.start(SERVE)
        self.assertIn("CUDA out of memory", self.output(sid, "kubectl logs deploy/llm"))
        self.run_cmds(sid, FIX[SERVE])
        self.assertIn("python3 (simulated)", self.output(sid, "kubectl exec deploy/llm -- nvidia-smi"))

    def test_a_smaller_model_does_not_count(self):
        sid = self.start(SERVE)
        self.run_cmds(sid, ["kubectl logs deploy/llm", "kubectl set env deployment/llm MODEL=small-llm-7b"])
        passed, message = ke.validate_k8s_lab(sid, SERVE)
        self.assertFalse(passed)
        self.assertIn("70b", message)


class SimulatedWorkloadTests(SimpleTestCase):
    def test_memory_and_gpu_counts_decide_the_outcome(self):
        env = {"MODEL": "large-llm-70b"}
        self.assertIn("out of memory", " ".join(k8s_aiwork.serving(env, 2, 0)["fail"]["log"]))
        self.assertIsNone(k8s_aiwork.serving(env, 4, 0)["fail"])
        self.assertIsNone(k8s_aiwork.serving({**env, "QUANTIZATION": "int8"}, 2, 0)["fail"])
        self.assertIn("only 1 GPU", " ".join(k8s_aiwork.serving({"TENSOR_PARALLEL": "2"}, 1, 0)["fail"]["log"]))
        self.assertEqual(k8s_aiwork.serving(env, 0, 0)["fail"]["reason"], "OOMKilled")
        self.assertIsNone(k8s_aiwork.serving({}, 0, 0)["fail"])
        self.assertGreater(k8s_aiwork.serving({"MAX_BATCH_SIZE": "32"}, 1, 0)["tps"],
                           k8s_aiwork.serving({"MAX_BATCH_SIZE": "1"}, 1, 0)["tps"])


class AppSandboxTests(SimpleTestCase):
    def test_the_program_cannot_reach_addresses_the_cluster_does_not_offer(self):
        code = ("from urllib.request import urlopen\n"
                "try:\n    urlopen('http://example.com/')\nexcept Exception as exc:\n    print('blocked', exc)\n")
        result = k8s_apprun.run({"a.py": code}, "a.py", [], {}, [], {}, cache=False)
        self.assertTrue(result["ran"], result)
        self.assertIn("blocked", result["log"])


class K8sAiScenarioFileTests(SimpleTestCase):
    def test_every_lab_has_a_complete_scenario(self):
        kl.LABS._load()
        for slug in SLUGS:
            with self.subTest(slug):
                folder = ROOT / "scenarios" / "kubernetes" / slug
                y = yaml.safe_load((folder / "scenario.yaml").read_text(encoding="utf-8"))
                self.assertEqual((y["slug"], y["technology"], y["simulation_type"]), (slug, "kubernetes", "kubernetes"))
                self.assertEqual(len(y["hints"]), 5)
                self.assertTrue(y["solution"]["summary"])
                self.assertEqual([s["task"] for s in y["guided_mode"]["steps"]], [t[0] for t in kl.LABS.labs[slug]["tasks"]])
                self.assertTrue((folder / "check.sh").exists())
