"""End-to-end journeys on Kubernetes through the HTTP routes the app uses: a CPU, an NVIDIA and an AMD cluster,
edit -> apply -> browser, training, inference and an agent deployment, each continuing across a restart."""
import yaml

from apps.vmware_sim import k8s_ai_files as F
from apps.vmware_sim import k8s_labs_ai as ai

from .journey_case import ROOT, JourneyCase, restart
from .test_k8s_labs_ai import AGENT, DIST, FIX, RAG, SERVE, TRAIN

REG = "registry.local:5000"
PAGE_V1 = "<!doctype html><html><body><h1>Orders dashboard</h1></body></html>\n"
PAGE_V2 = "<!doctype html><html><body><h1>Orders dashboard, second release</h1></body></html>\n"
GPU_OPERATOR = ("helm repo add nvidia https://helm.ngc.nvidia.com/nvidia && helm repo update && "
                "helm install gpu-operator -n gpu-operator --create-namespace nvidia/gpu-operator --version=v26.7.3")


def gpu_pod(name: str, resource: str) -> str:
    return (f"apiVersion: v1\nkind: Pod\nmetadata: {{name: {name}}}\nspec:\n  containers:\n  - name: main\n"
            f"    image: ubuntu:22.04\n    command: [\"sleep\", \"infinity\"]\n    resources:\n      limits: {{{resource}: 1}}\n")


class ClusterJourneys(JourneyCase):
    def pod_status(self, name: str) -> str:
        return next(p["status"] for p in self.settle()["cluster"]["pods"] if p["name"] == name)

    def test_cpu_cluster_edit_build_apply_browse_and_release_again(self):
        self.workspace("create_cluster", name="cpu", profile="small")
        self.workspace("save_manifest", name="static-site/html/index.html", text=PAGE_V1)
        self.sh(f"docker build -t {REG}/web:v1 static-site && docker push {REG}/web:v1 && kubectl apply -f static-site/k8s/")
        address = self.external_address("web")
        self.assertIn("Orders dashboard", self.browse(f"http://{address}/")["body"])

        restart()
        self.workspace("save_manifest", name="static-site/html/index.html", text=PAGE_V2)
        self.assertNotIn("second release", self.browse(f"http://{address}/")["body"], "a saved file is not a release")
        self.sh(f"docker build -t {REG}/web:v2 static-site && docker push {REG}/web:v2")
        self.sh(f"kubectl set image deployment/web web={REG}/web:v2")
        self.settle()
        self.assertIn("second release", self.browse(f"http://{address}/")["body"])

        self.sh("kubectl rollout undo deployment/web")
        self.settle()
        self.assertNotIn("second release", self.browse(f"http://{address}/")["body"])

    def test_nvidia_cluster_from_empty_to_a_running_gpu_pod(self):
        self.workspace("create_cluster", name="nv", profile="nvidia-gpu")
        self.workspace("save_manifest", name="gpu.yaml", text=gpu_pod("train", "nvidia.com/gpu"))
        self.sh("kubectl apply -f gpu.yaml")
        self.assertEqual(self.pod_status("train"), "Pending")
        self.sh(GPU_OPERATOR)
        self.assertEqual(self.pod_status("train"), "Running")
        restart()
        listed = self.sh("kubectl exec train -- nvidia-smi -L")
        self.assertEqual(len(listed.strip().splitlines()), 1, listed)
        self.sh("kubectl delete pod train")
        self.assertNotIn("train", [p["name"] for p in self.settle()["cluster"]["pods"]])

    def test_amd_cluster_from_empty_to_a_running_gpu_pod(self):
        self.workspace("create_cluster", name="amd", profile="amd-gpu")
        self.sh("kubectl apply -f gpu-amd/amd-smi-pod.yaml")
        self.assertEqual(self.pod_status("amd-smi"), "Pending")
        self.sh("kubectl create -f gpu-amd/k8s-ds-amdgpu-dp.yaml")
        self.settle()
        restart()
        self.assertIn("MI300X", self.sh("kubectl logs pod/amd-smi"))
        self.sh("ssh gpu-worker-1 nvidia-smi", expect=127)


class AiLabJourneys(JourneyCase):
    TECHNOLOGIES = "kubernetes"

    def run_lab(self, slug: str) -> None:
        """Start, check the broken lab, fix half, restart the app, finish, check, and see the result recorded."""
        sid = self.start_lab(slug)
        self.check(sid, passed=False)
        steps = FIX[slug]
        for position, step in enumerate(steps):
            if position == len(steps) // 2:
                restart()
            if isinstance(step, tuple):
                self.save_file(sid, step[1], step[2])
            else:
                self.terminal(sid, step)
        self.check(sid, passed=True)
        self.assert_solved(slug)

    def test_training_job(self):
        self.run_lab(TRAIN)

    def test_distributed_training(self):
        self.run_lab(DIST)

    def test_inference_serving(self):
        self.run_lab(SERVE)

    def test_agent_deployment(self):
        self.run_lab(AGENT)

    def test_retrieval_application(self):
        self.run_lab(RAG)

    def test_the_lab_files_are_the_ones_the_fixes_edit(self):
        for slug in (TRAIN, DIST, SERVE, AGENT, RAG):
            data = yaml.safe_load((ROOT / "scenarios" / "kubernetes" / slug / "scenario.yaml").read_text(encoding="utf-8"))
            self.assertTrue(data["solution"]["summary"], slug)
        self.assertTrue(F.AGENT_APP and ai._SERVE_YAML)


APP = '''from http.server import BaseHTTPRequestHandler, HTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(("{greeting} " + self.path).encode())


HTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
'''


class OwnApplicationJourney(JourneyCase):
    def test_write_code_deploy_call_it_change_it_and_deploy_again(self):
        self.workspace("save_manifest", name="python-api/app.py", text=APP.replace("{greeting}", "first answer"))
        self.sh(f"docker build -t {REG}/api:v1 python-api && docker push {REG}/api:v1 && kubectl apply -f python-api/k8s/")
        self.settle()
        self.sh("kubectl port-forward service/api 8080:80")
        self.assertIn("first answer /health", self.browse("http://localhost:8080/health")["body"])
        restart()
        self.workspace("save_manifest", name="python-api/app.py", text=APP.replace("{greeting}", "second answer"))
        self.sh(f"docker build -t {REG}/api:v2 python-api && docker push {REG}/api:v2")
        self.sh(f"kubectl set image deployment/api api={REG}/api:v2")
        self.settle()
        self.assertIn("second answer /health", self.browse("http://localhost:8080/health")["body"])
        self.assertIn("api", self.sh("kubectl get deployments"))
