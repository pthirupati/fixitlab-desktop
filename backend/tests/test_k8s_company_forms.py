"""Every one-click form of the Kubernetes console works on the company cluster, and shows in kubectl."""
from django.test import SimpleTestCase

from apps.vmware_sim import k8s_engine


class CompanyFormsTests(SimpleTestCase):
    sid = "company-forms"
    slug = ""

    def setUp(self):
        k8s_engine.drop_session(self.sid)
        self.addCleanup(k8s_engine.drop_session, self.sid)

    def act(self, action, **payload):
        self.cluster()  # the console loads the cluster before it offers a button
        return k8s_engine.apply_action(self.sid, action, payload)

    def ok(self, action, **payload):
        res = self.act(action, **payload)
        self.assertTrue(res["ok"], (action, res))
        return res

    def sh(self, line):
        return k8s_engine.run_command(self.sid, line, scenario_slug=self.slug)["output"]

    def cluster(self):
        return k8s_engine.get_state(self.sid, scenario_slug=self.slug)["cluster"]

    def row(self, key, name):
        return next((r for r in self.cluster()[key] if r["name"] == name), None)

    def test_seeded_pages_are_not_empty(self):
        cluster = self.cluster()
        self.assertTrue(cluster["company"])
        for key in ("network_policies", "hpas", "roles", "role_bindings", "pvcs", "pvs", "helm_releases", "ingresses"):
            self.assertTrue(cluster[key], key)
        self.assertEqual({r["status"] for r in cluster["helm_releases"]}, {"deployed"})
        self.assertEqual(self.row("pvcs", "db-data")["status"], "Bound")

    def test_workloads_services_ingress_and_policy(self):
        self.ok("create_deployment", name="shopfront", namespace="production", replicas=2, image="nginx:1.25")
        self.assertIn("shopfront", self.sh("kubectl get deploy -n production"))
        self.assertEqual(self.row("deployments", "shopfront")["readyReplicas"], 2)
        self.assertFalse(self.act("create_deployment", name="shopfront")["ok"])
        self.ok("create_deployment", name="billing")  # an image the registry has not seen yet
        self.assertEqual(self.row("deployments", "billing")["readyReplicas"], 1)
        self.ok("create_service", name="shopfront", port=80, target_port=80)
        self.assertIn("shopfront", self.sh("kubectl get endpoints shopfront -n production"))
        self.ok("create_ingress", name="shop-ing", host="shop.fixitlab.io", service="frontend")
        self.assertEqual(self.row("ingresses", "shop-ing")["rules"][0]["port"], 3000)
        self.ok("create_network_policy", name="allow-x", app="api")
        self.assertIn("allow-x", self.sh("kubectl get networkpolicy -n production"))
        self.ok("delete_deployment", name="shopfront")
        self.assertIsNone(self.row("deployments", "shopfront"))

    def test_config_secrets_and_encryption(self):
        self.ok("apply_configmap", name="app-config", data={"EXTRA": "1"})
        data = self.row("configmaps", "app-config")["data"]
        self.assertEqual((data["EXTRA"], data["LOG_LEVEL"]), ("1", "info"))
        self.ok("patch_resource", kind="configmap", name="app-config", namespace="production", patch={"data": {"lab.patched": "true"}})
        self.assertEqual(self.row("configmaps", "app-config")["data"]["lab.patched"], "true")
        self.ok("apply_secret", name="db-credentials", keys=["token"])
        self.assertEqual(self.row("secrets", "db-credentials")["dataKeys"], ["POSTGRES_PASSWORD", "POSTGRES_USER", "token"])
        self.assertFalse(self.act("rewrite_secrets")["ok"])
        self.ok("apply_encryption_config", providers=["aescbc"])
        self.assertEqual(self.row("secrets", "db-credentials")["storageEncoding"], "base64")
        self.ok("rewrite_secrets", namespace="production", name="db-credentials")
        self.assertEqual(self.row("secrets", "db-credentials")["storageEncoding"], "aescbc")
        self.ok("apply_external_secret", name="pay", secret_store="vault-backend", remote_key="prod/pay", target="pay-creds")
        self.assertEqual(self.row("secrets", "pay-creds")["source"], "external-secret")

    def test_namespaces_storage_autoscaling_and_rbac(self):
        self.ok("create_namespace", name="team-a", labels={"env": "dev"})
        self.assertIn("team-a", self.sh("kubectl get ns"))
        self.ok("delete_namespace", name="team-a")
        self.assertFalse(self.act("delete_namespace", name="kube-system")["ok"])
        self.ok("create_pvc", name="claim-1", capacity="10Gi")
        self.assertEqual(self.row("pvcs", "claim-1")["status"], "Bound")
        self.assertEqual(self.row("pvcs", "worker-logs")["status"], "Pending")
        self.ok("bind_pvc", pvc_name="worker-logs", namespace="production")
        self.assertEqual(self.row("pvcs", "worker-logs")["status"], "Bound")
        self.ok("create_hpa", name="web-hpa", target_ref="Deployment/frontend", min=2, max=4)
        self.assertIn("web-hpa", self.sh("kubectl get hpa -n production"))
        self.ok("create_role_binding", name="rb-1", role="secret-reader", subject="deploy-bot", subject_kind="User")
        self.assertIn("yes", self.sh("kubectl auth can-i list secrets --as=deploy-bot -n production"))

    def test_helm(self):
        self.ok("helm_install", name="chart-1")
        self.assertIn("chart-1", self.sh("helm list -n default"))
        self.assertFalse(self.act("helm_rollback", name="chart-1")["ok"])
        self.ok("helm_upgrade", name="chart-1")
        self.assertEqual(self.row("helm_releases", "chart-1")["revision"], 2)
        self.ok("helm_rollback", name="chart-1")
        self.assertEqual(self.row("helm_releases", "chart-1")["revision"], 3)
        self.ok("helm_uninstall", name="chart-1")
        self.assertIsNone(self.row("helm_releases", "chart-1"))

    def test_node_actions(self):
        self.ok("cordon_node", name="node1")
        self.assertTrue(self.row("nodes", "node1")["unschedulable"])
        self.ok("uncordon_node", name="node1")

    def test_a_value_cannot_add_a_command(self):
        res = self.act("create_deployment", name="x; kubectl delete ns production")
        self.assertFalse(res["ok"])
        self.assertIsNotNone(self.row("namespaces", "production"))


class CompanyOpenShiftTests(CompanyFormsTests):
    sid = "company-forms-ocp"
    slug = "openshift-console-tour"

    def test_projects_routes_builds_and_sccs(self):
        cluster = self.cluster()
        self.assertTrue(cluster["openshift"])
        self.assertEqual(cluster["openshift_routes"][0]["host"], "api.apps.fixitlab.local")
        self.assertTrue(cluster["sccs"])
        self.ok("create_openshift_project", name="proj-1")
        self.assertIsNotNone(self.row("openshift_projects", "proj-1"))
        self.ok("create_openshift_route", name="route-1", service="api")
        self.assertIn("route-1", self.sh("oc get routes -n production"))
        self.ok("start_openshift_build", name="api")
        self.assertIsNotNone(self.row("openshift_builds", "api-2"))
        # the company's own workloads still roll out under SCC admission
        self.sh("kubectl rollout restart deployment/nginx -n production")
        self.assertEqual(self.row("deployments", "nginx")["readyReplicas"], 3)
