"""The learner's own simulated cluster: persistence, contexts, project files, build/push/deploy and the Lab Browser."""

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from apps.labs.models import SimDocument
from apps.vmware_sim import k8s_files, k8s_world
from apps.vmware_sim import k8s_model as M
from apps.vmware_sim import k8s_workspace as ws

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "k8s-workspace-tests"}}

BUILD_WEB = ("docker build -t registry.local:5000/web:v1 static-site && docker push registry.local:5000/web:v1 "
             "&& kubectl apply -f static-site/k8s/")


@override_settings(CACHES=LOCMEM)
class WorkspaceTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = self._user("kira")

    def _user(self, name):
        return get_user_model().objects.create_user(username=name, email=f"{name}@example.com", password="pass12345")

    def run_line(self, line, user=None):
        return ws.run_line(user or self.user, line)

    def ok(self, line):
        result = self.run_line(line)
        self.assertEqual(result["exit_code"], 0, result["output"])
        return result["output"]

    def act(self, action, **payload):
        return ws.apply_action(self.user, action, payload)

    def settle(self, times=6):
        for _ in range(times):
            state = ws.get_state(self.user)
        return state

    def browse(self, url):
        result = self.act("http_request", url=url)
        self.assertTrue(result["ok"], result)
        return result["page"]

    def external_ip(self, name):
        service = next(s for s in self.settle()["cluster"]["services"] if s["name"] == name)
        return service["externalIP"]

    def pods(self, app):
        return [p for p in self.settle()["cluster"]["pods"] if p["labels"].get("app") == app]


class PersistenceTests(WorkspaceTestCase):
    def test_a_new_workspace_is_a_healthy_four_node_cluster_with_starter_files(self):
        state = self.settle(1)
        self.assertTrue(state["graded"])
        self.assertEqual(len(state["cluster"]["nodes"]), 4)
        self.assertEqual({n["version"] for n in state["cluster"]["nodes"]}, {ws.DEFAULT_VERSION})
        self.assertEqual(state["summary"]["pods_running"], state["summary"]["pods_total"])
        self.assertIn("static-site/Dockerfile", state["cluster"]["manifest_files"])
        self.assertIn("python-api/app.py", state["cluster"]["manifest_files"])
        for hidden in ("objs", "files", "registry", "image_content", "_docker"):
            self.assertNotIn(hidden, state["cluster"])

    def test_objects_and_files_survive_a_cleared_cache(self):
        self.ok("kubectl create namespace keepme")
        self.assertTrue(self.act("save_manifest", name="notes/todo.txt", text="hello\n")["ok"])
        self.assertEqual(SimDocument.objects.filter(user=self.user, engine="k8s_workspace").count(), 1)
        cache.clear()
        self.assertIn("keepme", self.ok("kubectl get namespaces"))
        self.assertEqual(self.act("read_manifest", name="notes/todo.txt")["text"], "hello\n")

    def test_reset_cluster_empties_it_and_keeps_files_and_reset_restores_the_starters(self):
        self.ok("kubectl create namespace gone")
        self.act("save_manifest", name="mine.yaml", text="x\n")
        self.assertTrue(self.act("reset_cluster")["ok"])
        self.assertEqual(self.run_line("kubectl get namespace gone")["exit_code"], 1)
        self.assertTrue(self.act("read_manifest", name="mine.yaml")["ok"])
        self.assertTrue(self.act("reset")["ok"])
        self.assertFalse(self.act("read_manifest", name="mine.yaml")["ok"])

    def test_two_users_do_not_share_a_cluster(self):
        other = self._user("noor")
        self.ok("kubectl create namespace private")
        self.assertEqual(self.run_line("kubectl get namespace private", user=other)["exit_code"], 1)

    def test_the_api_needs_sign_in_and_is_not_reachable_as_a_lab_session(self):
        anonymous = APIClient()
        self.assertIn(anonymous.get(reverse("k8s-workspace-state")).status_code, (401, 403))
        client = APIClient()
        client.force_authenticate(self.user)
        self.assertEqual(client.get(reverse("k8s-workspace-state")).status_code, 200)
        response = client.post(reverse("k8s-workspace-action"), {"action": "kubectl", "payload": {"line": "kubectl get nodes"}},
                               format="json")
        self.assertEqual(response.status_code, 200)
        self.assertIn("worker-3", response.data["output"])
        refused = client.post(reverse("k8s-workspace-action"), {"action": "use_cluster", "payload": {"name": "nope"}}, format="json")
        self.assertEqual(refused.status_code, 400)
        lab_route = reverse("k8s-sim-state", kwargs={"session_id": ws.env_id(self.user)})
        self.assertEqual(client.get(lab_route).status_code, 404)


class ClusterTests(WorkspaceTestCase):
    def test_clusters_have_their_own_objects_versions_and_contexts(self):
        self.assertTrue(self.act("create_cluster", name="stage", version="v1.38.0", profile="small")["ok"])
        self.ok("kubectl create namespace only-stage")
        self.assertIn("Server Version: v1.38.0", self.ok("kubectl version"))
        nodes = self.ok("kubectl get nodes")
        self.assertIn("v1.38.0", nodes)
        self.assertNotIn("worker-3", nodes)
        self.assertEqual(self.ok("kubectl config current-context"), "kubernetes-admin@stage")
        self.ok("kubectl config use-context kubernetes-admin@home")
        self.assertEqual(self.run_line("kubectl get namespace only-stage")["exit_code"], 1)
        self.assertIn(f"Server Version: {ws.DEFAULT_VERSION}", self.ok("kubectl version"))
        self.ok("kubectl --context kubernetes-admin@stage get namespace only-stage")
        self.assertEqual(self.ok("kubectl config current-context"), "kubernetes-admin@home")
        self.assertIn("v1.38.0", self.ok("kubectl config use-context kubernetes-admin@stage && kubectl get nodes"))
        self.assertIn("kubernetes-admin@home", self.ok("kubectl config get-contexts -o name"))
        self.assertEqual(self.run_line("kubectl --context nope get pods")["exit_code"], 1)

    def test_a_single_node_cluster_runs_workloads_on_the_control_plane(self):
        self.assertTrue(self.act("create_cluster", name="solo", version=ws.DEFAULT_VERSION, profile="single")["ok"])
        self.ok("kubectl create deployment web --image=nginx:1.27")
        state = self.settle()
        self.assertEqual([n["name"] for n in state["cluster"]["nodes"]], ["cp-1"])
        self.assertEqual({p["node"] for p in state["cluster"]["pods"] if p["labels"].get("app") == "web"}, {"cp-1"})

    def test_cluster_limits_and_names(self):
        self.assertFalse(self.act("create_cluster", name="Bad Name")["ok"])
        self.assertFalse(self.act("create_cluster", name="old", version="v1.30.4")["ok"])
        self.assertFalse(self.act("delete_cluster", name="home")["ok"])
        self.assertTrue(self.act("create_cluster", name="a")["ok"])
        self.assertTrue(self.act("create_cluster", name="b")["ok"])
        self.assertFalse(self.act("create_cluster", name="c")["ok"])
        self.assertTrue(self.act("delete_cluster", name="b")["ok"])
        self.assertEqual([c["name"] for c in self.settle(1)["workspace"]["clusters"]], ["home", "a"])


class BuildAndBrowseTests(WorkspaceTestCase):
    def test_an_image_that_was_not_pushed_cannot_be_pulled(self):
        self.ok("docker build -t registry.local:5000/web:v1 static-site")
        self.ok("kubectl apply -f static-site/k8s/")
        self.assertEqual({p["status"] for p in self.pods("web")}, {"ImagePullBackOff"})

    def test_build_push_apply_then_the_page_is_served_from_the_built_files(self):
        self.ok(BUILD_WEB)
        self.assertEqual({p["status"] for p in self.pods("web")}, {"Running"})
        page = self.browse(f"http://{self.external_ip('web')}")
        self.assertEqual(page["status"], 200, page)
        self.assertEqual(page["content_type"], "text/html")
        self.assertIn("Hello from my cluster", page["body"])
        self.assertIn("#326ce5", page["body"])  # the stylesheet is inlined
        missing = self.browse(f"http://{self.external_ip('web')}/nothing.html")
        self.assertEqual(missing["status"], 404)

    def test_an_edit_needs_a_new_image_and_new_pods(self):
        self.ok(BUILD_WEB)
        url = f"http://{self.external_ip('web')}/"
        digest = self.ok("docker images --digests registry.local:5000/web")
        self.act("save_manifest", name="static-site/html/index.html", text="<html><body>second version</body></html>\n")
        self.ok("docker build -t registry.local:5000/web:v1 static-site && docker push registry.local:5000/web:v1")
        self.assertNotEqual(self.ok("docker images --digests registry.local:5000/web"), digest)
        self.assertIn("Hello from my cluster", self.browse(url)["body"])  # running pods keep what they pulled
        self.ok("kubectl rollout restart deployment/web")
        self.settle()
        self.assertIn("second version", self.browse(url)["body"])

    def test_a_broken_dockerfile_fails_the_build(self):
        self.act("save_manifest", name="static-site/Dockerfile", text="COPY html/ /usr/share/nginx/html/\n")
        result = self.run_line("docker build -t registry.local:5000/web:v1 static-site")
        self.assertNotEqual(result["exit_code"], 0)
        self.assertIn("dockerfile parse error", result["output"])

    def test_docker_run_is_not_offered(self):
        result = self.run_line("docker run nginx")
        self.assertNotEqual(result["exit_code"], 0)
        self.assertIn("not available", result["output"])

    def test_node_port_ingress_and_port_forward(self):
        self.ok(BUILD_WEB)
        self.ok("kubectl expose deployment web --name=web-np --type=NodePort --port=80")
        state = self.settle()
        node_port = next(s for s in state["cluster"]["services"] if s["name"] == "web-np")["ports"][0]["nodePort"]
        node = next(n for n in state["cluster"]["nodes"] if n["name"] == "worker-1")
        self.assertIn("Hello from", self.browse(f"http://{node['internalIP']}:{node_port}")["body"])

        self.ok("kubectl create ingress web --class=nginx --rule='web.lab.local/*=web:80'")
        self.assertIn("Hello from", self.browse("http://web.lab.local/")["body"])

        self.assertFalse(self.browse("http://localhost:8080")["ok"])
        self.assertIn("Forwarding from 127.0.0.1:8080 -> 80", self.ok("kubectl port-forward svc/web 8080:80"))
        self.assertIn("Hello from", self.browse("http://localhost:8080")["body"])
        self.assertIn("inside the cluster", self.browse("http://web.default.svc.cluster.local")["error"])

    def test_a_network_policy_or_a_wrong_selector_shows_in_the_browser(self):
        self.ok(BUILD_WEB)
        url = f"http://{self.external_ip('web')}/"
        deny = ("apiVersion: networking.k8s.io/v1\nkind: NetworkPolicy\nmetadata: {name: deny}\n"
                "spec:\n  podSelector: {}\n  policyTypes: [Ingress]\n")
        self.assertTrue(self.act("apply_manifest", text=deny)["ok"])
        self.assertIn("Timeout", self.browse(url)["error"])
        self.ok("kubectl delete networkpolicy deny")
        self.ok("kubectl patch service web -p '{\"spec\":{\"selector\":{\"app\":\"nobody\"}}}'")
        self.assertFalse(self.browse(url)["ok"])

    def test_python_application_code_is_really_run(self):
        self.ok("docker build -t registry.local:5000/api:v1 python-api && docker push registry.local:5000/api:v1 "
                "&& kubectl apply -f python-api/k8s")
        self.assertEqual({p["status"] for p in self.pods("api")}, {"Running"})
        self.ok("kubectl port-forward deployment/api 9000:8000")
        page = self.browse("http://localhost:9000")
        self.assertEqual(page["status"], 200, page)
        self.assertIn("hello from the API", page["body"])

    def test_node_application_code_is_really_run(self):
        self.act("save_manifest", name="js/Dockerfile",
                 text='FROM node:22-alpine\nWORKDIR /app\nCOPY s.js .\nEXPOSE 8000\nCMD ["node", "s.js"]\n')
        self.act("save_manifest", name="js/s.js",
                 text="const http = require('http');\n"
                      "http.createServer((req, res) => res.end('sum ' + (2 + 3))).listen(8000);\n")
        self.ok("docker build -t registry.local:5000/js:v1 js && docker push registry.local:5000/js:v1 "
                "&& kubectl create deployment js --image=registry.local:5000/js:v1")
        self.settle()
        self.ok("kubectl port-forward deployment/js 9100:8000")
        page = self.browse("http://localhost:9100")
        self.assertEqual(page["status"], 200, page)
        self.assertIn("sum 5", page["body"])

    def test_a_missing_script_crashes_the_pod_with_the_interpreter_message(self):
        self.act("save_manifest", name="python-api/Dockerfile",
                 text="FROM python:3.12-slim\nWORKDIR /app\nCOPY app.py .\nEXPOSE 8000\nCMD [\"python\", \"main.py\"]\n")
        self.ok("docker build -t registry.local:5000/api:v1 python-api && docker push registry.local:5000/api:v1 "
                "&& kubectl apply -f python-api/k8s")
        pods = self.pods("api")
        self.assertEqual({p["status"] for p in pods}, {"CrashLoopBackOff"})
        self.assertIn("can't open file '/app/main.py'", self.ok(f"kubectl logs {pods[0]['name']}"))


class ProjectFileTests(WorkspaceTestCase):
    def test_paths_cannot_leave_the_project(self):
        for name in ("../etc/passwd", "/etc/passwd", "a/../../b", "bad name"):
            self.assertFalse(self.act("save_manifest", name=name, text="x")["ok"], name)
        self.assertFalse(self.act("read_manifest", name="../secrets")["ok"])

    def test_the_terminal_sees_editor_files_and_directories(self):
        self.act("save_manifest", name="app/cfg/one.yaml", text="apiVersion: v1\nkind: ConfigMap\nmetadata: {name: one}\n")
        self.act("save_manifest", name="app/two.yaml", text="apiVersion: v1\nkind: ConfigMap\nmetadata: {name: two}\n")
        self.assertIn("app/", self.ok("ls"))
        self.assertEqual(self.ok("ls app").split(), ["cfg/", "two.yaml"])
        self.assertIn("name: two", self.ok("cat app/two.yaml"))
        out = self.ok("kubectl apply -f app/")
        self.assertIn("configmap/two created", out)
        self.assertNotIn("configmap/one", out)
        self.assertIn("configmap/one created", self.ok("kubectl apply -R -f app/"))

    def test_rename_delete_and_restoring_a_starter(self):
        self.assertTrue(self.act("rename_file", name="README.md", new_name="docs/README.md")["ok"])
        self.assertFalse(self.act("read_manifest", name="README.md")["ok"])
        self.assertTrue(self.act("delete_file", name="static-site")["ok"])
        self.assertFalse(self.act("read_manifest", name="static-site/Dockerfile")["ok"])
        self.assertTrue(self.act("add_starter", name="static-site")["ok"])
        self.assertTrue(self.act("read_manifest", name="static-site/Dockerfile")["ok"])


class UnchangedDefaultsTests(SimpleTestCase):
    def test_the_graded_world_is_what_it_was(self):
        state = k8s_world.new_world(seed="x")
        self.assertEqual(state["cluster_version"], M.SERVER_VERSION)
        self.assertEqual(sorted(n["metadata"]["name"] for n in M.listing(state, "Node")), ["cp-1", "worker-1", "worker-2", "worker-3"])
        self.assertEqual(M.get(state, "Node", "", "cp-1")["spec"]["taints"][0]["effect"], "NoSchedule")
        self.assertNotIn("workspace", state)

    def test_file_rules(self):
        files = {}
        self.assertEqual(k8s_files.write(files, "./a/b.txt", "x"), "a/b.txt")
        with self.assertRaises(k8s_files.FileError):
            k8s_files.write(files, "a", "x")
        with self.assertRaises(k8s_files.FileError):
            k8s_files.write(files, "a/b.txt/c", "x")
        with self.assertRaises(k8s_files.FileError):
            k8s_files.write(files, "big", "x" * (k8s_files.MAX_FILE_BYTES + 1))
