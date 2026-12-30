"""CustomResourceDefinitions, finalizers, RuntimeClass, minDomains, the scheduling view, KWOK nodes and GPU faults."""
from apps.vmware_sim import k8s_ctl as C
from apps.vmware_sim import k8s_engine
from apps.vmware_sim import k8s_model as M
from apps.vmware_sim import k8s_sched_view

from .test_k8s_gpu import INSTALL, GpuCase, holder
from .test_sim_gaps import K8sCase, deployment

CRD = """
apiVersion: apiextensions.k8s.io/v1
kind: CustomResourceDefinition
metadata: {name: crontabs.stable.example.com}
spec:
  group: stable.example.com
  scope: Namespaced
  names: {plural: crontabs, singular: crontab, kind: CronTab, shortNames: [ct]}
  versions:
  - name: v1
    served: true
    storage: true
    additionalPrinterColumns:
    - {name: Spec, type: string, jsonPath: .spec.cronSpec}
    - {name: Replicas, type: integer, jsonPath: .spec.replicas}
    schema:
      openAPIV3Schema:
        type: object
        properties:
          spec:
            type: object
            required: [image]
            properties:
              cronSpec: {type: string, pattern: '^(\\d+|\\*)(/\\d+)?(\\s+(\\d+|\\*)(/\\d+)?){4}$'}
              image: {type: string}
              replicas: {type: integer, minimum: 1, maximum: 10, default: 1}
"""


def cron(name="my-cron", spec="cronSpec: '* * * * */5', image: cron:1", extra=""):
    return (f"apiVersion: stable.example.com/v1\nkind: CronTab\nmetadata: {{name: {name}{extra}}}\n"
            f"spec: {{{spec}}}\n")


class FileCase(K8sCase):
    def put(self, text, name="t.yaml"):
        self.state.setdefault("files", {})[f"/home/lab/{name}"] = text
        return self.run_line(f"kubectl apply -f {name}")

    def applied(self, text):
        out, code = self.put(text)
        self.assertEqual(code, 0, out)
        return out


class CustomResourceTests(FileCase):
    def test_an_instance_needs_its_definition_first(self):
        out, code = self.put(cron())
        self.assertNotEqual(code, 0)
        self.assertIn('no matches for kind "CronTab"', out)
        self.assertIn("ensure CRDs are installed first", out)
        out, code = self.run_line("kubectl get crontabs")
        self.assertIn('the server doesn\'t have a resource type "crontabs"', out)

    def test_create_list_and_describe(self):
        self.assertIn("customresourcedefinition.apiextensions.k8s.io/crontabs.stable.example.com created", self.applied(CRD))
        self.assertIn("crontab.stable.example.com/my-cron created", self.applied(cron()))
        table = self.ok("kubectl get ct")
        self.assertRegex(table, r"NAME\s+SPEC\s+REPLICAS")
        self.assertRegex(table, r"my-cron\s+\* \* \* \* \*/5\s+1")
        self.assertIn("my-cron", self.ok("kubectl get crontabs.stable.example.com"))
        self.assertIn("replicas: 1", self.ok("kubectl get crontab my-cron -o yaml"))  # schema default
        self.assertNotIn("status:", self.ok("kubectl get crontab my-cron -o yaml"))
        self.assertIn("crontabs", self.ok("kubectl api-resources"))
        self.assertIn("crontabs.stable.example.com", self.ok("kubectl get crd"))
        self.assertIn("Cron Spec:", self.ok("kubectl describe crontab my-cron"))

    def test_the_schema_is_enforced(self):
        self.applied(CRD)
        out, code = self.put(cron(spec="cronSpec: '* * * *', image: x, replicas: 15"))
        self.assertNotEqual(code, 0)
        self.assertIn('CronTab.stable.example.com "my-cron" is invalid', out)
        self.assertIn("spec.replicas in body should be less than or equal to 10", out)
        self.assertIn("spec.cronSpec in body should match", out)
        out, code = self.put(cron(spec="replicas: two"))
        self.assertIn("spec.image: Required value", out)
        self.assertIn('spec.replicas in body must be of type integer: "string"', out)
        out, code = self.put(cron(spec="image: x, colour: red"))
        self.assertIn('strict decoding error: unknown field "spec.colour"', out)
        self.assertIn("No resources found", self.ok("kubectl get crontabs"))

    def test_patch_needs_a_merge_patch(self):
        self.applied(CRD)
        self.applied(cron())
        out, code = self.run_line("""kubectl patch crontab my-cron -p '{"spec":{"replicas":3}}'""")
        self.assertIn("UnsupportedMediaType", out)
        self.ok("""kubectl patch crontab my-cron --type=merge -p '{"spec":{"replicas":3}}'""")
        self.assertRegex(self.ok("kubectl get crontab"), r"\s3")
        out, code = self.run_line("""kubectl patch crontab my-cron --type=merge -p '{"spec":{"replicas":0}}'""")
        self.assertIn("greater than or equal to 1", out)

    def test_bad_definitions_are_refused(self):
        out, code = self.put(CRD.replace("name: crontabs.stable.example.com", "name: wrong.example.com"))
        self.assertIn('must be spec.names.plural+"."+spec.group', out)
        out, code = self.put(CRD.replace("image: {type: string}", "image: {type: string, x-kubernetes-validations: []}"))
        self.assertIn("not modelled", out)
        self.assertIn("No resources found", self.ok("kubectl get crd"))

    def test_deleting_the_definition_deletes_the_resources(self):
        self.applied(CRD)
        self.applied(cron())
        self.ok("kubectl delete crd crontabs.stable.example.com")
        out, code = self.run_line("kubectl get crontabs")
        self.assertNotEqual(code, 0)
        self.applied(CRD)
        self.assertIn("No resources found", self.ok("kubectl get crontabs"))

    def test_a_finalizer_keeps_resource_and_definition_terminating(self):
        self.applied(CRD)
        self.applied(cron(extra=", finalizers: [example.com/wait]"))
        self.ok("kubectl delete crd crontabs.stable.example.com")
        self.assertIn("my-cron", self.ok("kubectl get crontabs"))
        self.assertIn("deletionTimestamp", self.ok("kubectl get crontab my-cron -o yaml"))
        out, code = self.put(cron("second"))
        self.assertIn("create not allowed while custom resource definition is terminating", out)
        out, code = self.run_line("""kubectl patch crontab my-cron --type=merge -p '{"metadata":{"finalizers":["example.com/wait","x/y"]}}'""")
        self.assertIn("no new finalizers can be added", out)
        self.ok("""kubectl patch crontab my-cron --type=merge -p '{"metadata":{"finalizers":null}}'""")
        self.assertIn("No resources found", self.ok("kubectl get crd"))

    def test_a_terminating_namespace_says_why(self):
        self.applied(CRD)
        self.ok("kubectl create namespace hold")
        self.applied(cron(extra=", namespace: hold, finalizers: [example.com/wait]"))
        self.ok("kubectl delete namespace hold")
        out = self.ok("kubectl get namespace hold -o yaml")
        self.assertIn("NamespaceFinalizersRemaining", out)
        self.assertIn("example.com/wait in 1 resource instances", out)
        self.ok("""kubectl patch crontab my-cron -n hold --type=merge -p '{"metadata":{"finalizers":null}}'""")
        out, code = self.run_line("kubectl get namespace hold")
        self.assertIn("NotFound", out)


RUNTIME = """
apiVersion: node.k8s.io/v1
kind: RuntimeClass
metadata: {name: gvisor}
handler: runsc
overhead: {podFixed: {cpu: 250m, memory: 64Mi}}
"""


class RuntimeClassTests(FileCase):
    def test_a_missing_class_is_refused(self):
        out, code = self.put("apiVersion: v1\nkind: Pod\nmetadata: {name: p}\nspec:\n  runtimeClassName: nope\n"
                             "  containers: [{name: c, image: 'nginx:1.27'}]\n")
        self.assertIn('pod rejected: RuntimeClass "nope" not found', out)

    def test_overhead_counts_and_the_handler_must_exist_on_the_node(self):
        self.applied(RUNTIME)
        self.assertIn("runsc", self.ok("kubectl get runtimeclass"))
        self.apply(deployment("boxed", extra="runtimeClassName: gvisor"))
        pod = self.pods("boxed")[0]
        self.assertEqual(C.pod_requests(pod), (350, 64 * 1024 * 1024))
        described = self.ok(f"kubectl describe pod {M.name_of(pod)}")
        self.assertIn("Runtime Class Name:", described)
        self.assertIn('no runtime for "runsc" is configured', described)
        self.assertIn("ContainerCreating", self.ok("kubectl get pods"))
        M.get(self.state, "Node", "", pod["spec"]["nodeName"])["_host"]["handlers"] = ["runsc"]
        C.reconcile(self.state)
        self.assertIn("Running", self.ok("kubectl get pods"))


class MinDomainsTests(FileCase):
    def spread(self, extra=""):
        return deployment("web", replicas=6, extra=(
            "topologySpreadConstraints: [{maxSkew: 1, topologyKey: topology.kubernetes.io/zone, whenUnsatisfiable: "
            f"DoNotSchedule, labelSelector: {{matchLabels: {{app: web}}}}{extra}}}]"))

    def zones(self):
        return {M.labels_of(n).get("topology.kubernetes.io/zone") for n in M.listing(self.state, "Node")
                if not n["spec"].get("taints")}

    def test_fewer_domains_than_min_domains_holds_pods_back(self):
        count = len(self.zones())
        self.apply(self.spread(f", minDomains: {count + 1}"))
        pending = [p for p in self.pods("web") if not p["spec"].get("nodeName")]
        self.assertEqual(len(pending), 6 - count)  # maxSkew 1 over a global minimum of 0

    def test_enough_domains_places_them_all(self):
        self.apply(self.spread(f", minDomains: {len(self.zones())}"))
        self.assertTrue(all(p["spec"].get("nodeName") for p in self.pods("web")))

    def test_min_domains_needs_do_not_schedule(self):
        out, code = self.put(self.spread(", minDomains: 3").replace("DoNotSchedule", "ScheduleAnyway"))
        self.assertIn("can only use minDomains if whenUnsatisfiable=DoNotSchedule", out)


class SchedulingViewTests(FileCase):
    def test_each_node_shows_the_refusing_plugin_and_the_scores_pick_the_same_node(self):
        first = M.listing(self.state, "Node")[-1]
        self.ok(f"kubectl taint nodes {M.name_of(first)} team=a:NoSchedule")
        self.apply(deployment("web"))
        pod = self.pods("web")[0]
        view = k8s_sched_view.explain(self.state, pod)
        rows = {r["name"]: r for r in view["nodes"]}
        self.assertEqual(rows[M.name_of(first)]["filters"]["TaintToleration"], "node(s) had untolerated taint {team: a}")
        self.assertNotIn("NodeResourcesFit", rows[M.name_of(first)]["filters"])  # filtering stops at the first refusal
        feasible = [r for r in view["nodes"] if r["total"] is not None]
        self.assertEqual(view["selected"], sorted(feasible, key=lambda r: (-r["total"], r["name"]))[0]["name"])
        text = self.ok(f"scheduler-explain {M.name_of(pod)}")
        self.assertIn("not a kubectl command", text)
        self.assertIn("TaintToleration", text)

    def test_resource_shortage_is_named_like_the_event(self):
        self.apply(deployment("big", cpu="64"))
        view = k8s_sched_view.explain(self.state, self.pods("big")[0])
        self.assertIn("Insufficient cpu", [r["filters"].get("NodeResourcesFit") for r in view["nodes"]])
        self.assertEqual(view["selected"], "")

    def test_the_console_action(self):
        self.apply(deployment("web"))
        res = k8s_engine.object_action(self.state, "scheduling_view", {"name": M.name_of(self.pods("web")[0])},
                                       run=None, save=lambda: None)
        self.assertTrue(res["ok"])
        self.assertTrue(res["view"]["nodes"])


class KwokTests(FileCase):
    def test_fake_nodes_take_pods_but_have_nothing_to_look_into(self):
        self.ok("kwokctl scale node --replicas 100")
        self.assertEqual(self.ok("kubectl get nodes -l type=kwok --no-headers").count("Ready"), 100)
        self.apply(deployment("web", replicas=40, extra="nodeSelector: {type: kwok}"))
        self.assertTrue(all(p["spec"]["nodeName"].startswith("node-") for p in self.pods("web")))
        self.assertEqual(self.ok("kubectl get pods --no-headers").count("Running"), 40)
        name = M.name_of(self.pods("web")[0])
        for line in (f"kubectl logs {name}", f"kubectl exec {name} -- ls", "ssh node-000000 uptime"):
            out, code = self.run_line(line)
            self.assertNotEqual(code, 0, line)
            self.assertIn("KWOK fake node", out)
        self.ok("kwokctl scale node --replicas 0")
        self.assertNotIn("node-000000", self.ok("kubectl get nodes"))
        out, code = self.run_line("kwokctl scale node --replicas 100000")
        self.assertIn("at most 200", out)

    def test_a_node_manifest_needs_the_kwok_annotation(self):
        out, code = self.put("apiVersion: v1\nkind: Node\nmetadata: {name: real}\n")
        self.assertIn("created by its kubelet", out)
        self.applied("apiVersion: v1\nkind: Node\nmetadata: {name: fake-1, annotations: {kwok.x-k8s.io/node: fake}}\n")
        self.assertRegex(self.ok("kubectl get node fake-1"), r"fake-1\s+Ready")


class GpuFaultTests(GpuCase):
    profile = "nvidia-gpu"

    def allocatable(self):
        return self.ok("kubectl get node gpu-worker-1 -o jsonpath='{.status.allocatable.nvidia\\.com/gpu}'").strip()

    def test_an_xid_takes_a_gpu_out_until_the_plugin_restarts(self):
        self.ok(INSTALL)
        self.settle()
        self.ok("ssh gpu-worker-1 nvml-mock-ctl fail --gpu 0 --mode fallen_off_bus --xid 79")
        self.settle()
        self.assertEqual(self.allocatable(), "7")
        self.assertIn("Xid", self.ok("ssh gpu-worker-1 dmesg"))
        self.ok("ssh gpu-worker-1 nvml-mock-ctl reset --gpu all")
        self.settle()
        self.assertEqual(self.allocatable(), "7")  # clearing the fault alone does not restore health
        for line in self.ok("kubectl get pods -n gpu-operator -o name").split():
            if "device-plugin" in line:
                self.ok(f"kubectl delete {line} -n gpu-operator")
        self.settle()
        self.assertEqual(self.allocatable(), "8")

    def test_application_xids_and_unknown_subcommands(self):
        self.ok(INSTALL)
        self.settle()
        self.ok("ssh gpu-worker-1 nvml-mock-ctl fail --gpu 1 --mode ecc_uncorrectable --xid 31")
        self.settle()
        self.assertEqual(self.allocatable(), "8")
        self.assertIn("xid.code=31", self.ok("ssh gpu-worker-1 nvml-mock-ctl status"))
        res = self.run_line("ssh gpu-worker-1 nvml-mock-ctl fabric-health --gpu 0 healthy")
        self.assertNotEqual(res["exit_code"], 0)
        self.assertIn("not modelled", res["output"])


class OpenShiftTests(GpuCase):
    profile = "openshift"

    def test_projects_and_routes(self):
        self.assertIn('Now using project "shop"', self.ok("oc new-project shop"))
        self.assertIn('Using project "shop"', self.ok("oc project"))
        self.assertIn("shop", self.ok("oc get projects"))
        self.ok("oc create deployment web --image=nginx:1.27")
        self.ok("oc expose deployment web --port=80")
        self.assertIn("route.route.openshift.io/web exposed", self.ok("oc expose service web"))
        self.assertIn("web-shop.apps.ocp.lab.example.com", self.ok("oc get routes"))
        out = self.run_line("oc new-app nginx")
        self.assertNotEqual(out["exit_code"], 0)
        self.assertIn("not modelled", out["output"])

    def test_a_root_image_needs_the_anyuid_scc(self):
        self.ok("oc new-project shop")
        self.ok("oc create deployment web --image=nginx:1.27")
        self.settle()
        self.assertIn("CrashLoopBackOff", self.ok("oc get pods"))
        self.assertIn('added: "default"', self.ok("oc adm policy add-scc-to-user anyuid -z default"))
        self.ok("oc rollout restart deployment/web")
        self.settle()
        out = self.ok("oc get pods")
        self.assertIn("Running", out)
        self.assertNotIn("CrashLoopBackOff", out)

    def test_privileged_pods_are_refused(self):
        self.ok("oc new-project shop")
        self.apply("apiVersion: v1\nkind: ServiceAccount\nmetadata: {name: x, namespace: shop}\n")
        self.assertTrue(self.act("save_manifest", name="p.yaml", text=(
            "apiVersion: v1\nkind: Pod\nmetadata: {name: p, namespace: shop}\nspec:\n  containers:\n  - name: c\n"
            "    image: ubuntu:22.04\n    securityContext: {privileged: true}\n"))["ok"])
        out = self.run_line("oc apply -f p.yaml")
        self.assertIn("unable to validate against any security context constraint", out["output"])

    def test_a_plain_cluster_has_no_oc_or_routes(self):
        self.assertTrue(self.act("create_cluster", name="plain", profile="small")["ok"])
        self.assertEqual(self.run_line("oc get pods")["exit_code"], 127)
        self.assertIn("resource type", self.run_line("kubectl get routes")["output"])


RAY = """apiVersion: ray.io/v1
kind: RayCluster
metadata: {name: train}
spec:
  headGroupSpec:
    template:
      spec:
        containers:
        - {name: ray-head, image: 'rayproject/ray:2.41.0', resources: {limits: {cpu: 1, memory: 2Gi}}}
  workerGroupSpecs:
  - groupName: gpu
    replicas: 2
    template:
      spec:
        containers:
        - {name: ray-worker, image: 'rayproject/ray:2.41.0', resources: {limits: {cpu: 2, memory: 4Gi, nvidia.com/gpu: 4}}}
"""


class RayClusterTests(GpuCase):
    profile = "nvidia-gpu"

    def test_the_operator_builds_the_cluster_and_ray_status_reports_it(self):
        self.ok(INSTALL)
        self.ok("helm repo add kuberay https://ray-project.github.io/kuberay-helm/")
        self.ok("helm install kuberay-operator kuberay/kuberay-operator")
        self.settle()
        self.apply(RAY)
        self.settle()
        table = self.ok("kubectl get raycluster")
        self.assertRegex(table, r"DESIRED WORKERS\s+AVAILABLE WORKERS")
        self.assertRegex(table, r"train\s+2\s+2\s+5\s+10Gi\s+8\s+ready")
        pods = self.ok("kubectl get pods -o name").split()
        head = next(p for p in pods if "train-head" in p)
        status = self.ok(f"kubectl exec {head.split('/')[1]} -- ray status")
        self.assertIn("8.0 GPU", status)
        self.assertEqual(len([p for p in pods if "gpu-worker" in p]), 2)
        self.ok("kubectl delete raycluster train")
        self.settle()
        self.assertNotIn("train-", self.run_line("kubectl get pods,svc")["output"])
