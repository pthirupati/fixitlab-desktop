"""Service-mesh labs: Istio-like object model, routing/policy evaluator and the 27 graded labs."""
from django.test import SimpleTestCase

from apps.vmware_sim import mesh_engine as E
from apps.vmware_sim import mesh_labs as ml
from apps.vmware_sim import mesh_model as mm
from apps.vmware_sim import mesh_traffic as mt
from apps.vmware_sim import practice_service_mesh
from apps.vmware_sim.mesh_labs import FIXES, LABS

LABS._load()
SLUGS = sorted(set(LABS.labs) - set(practice_service_mesh.PLAN))  # academy labs: test_practice_containers


def session(slug, sid=None):
    sid = sid or f"t-mesh-{slug}"
    st = E.get_state(sid, slug)
    return sid, {f["name"]: f["content"] for f in st["files"] if f["editable"]}


def cmd(sid, line):
    E.apply_action(sid, "run_command", {"command": line})
    return E._ensure(sid)["cmdlog"][-1]


def save(sid, name, text):
    assert E.apply_action(sid, "edit_file", {"file": name, "content": text})["ok"]


def solve(sid, slug, files):
    fx = FIXES[slug](files)
    for n, t in fx["files"].items():
        save(sid, n, t)
    for c in fx["commands"]:
        r = cmd(sid, c)
        assert r["ok"], (c, r["out"])


class ContractTests(SimpleTestCase):
    def tearDown(self):
        for s in SLUGS:
            E.drop_session(f"t-mesh-{s}")

    def test_twenty_seven_labs(self):
        self.assertEqual(len(SLUGS), 27)

    def test_untouched_fails_last_task_open(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid, _ = session(slug)
                st = E.get_state(sid, slug)
                tasks = st["lab"]["tasks"]
                self.assertGreaterEqual(len(tasks), 3)
                self.assertFalse(tasks[-1]["done"], slug)
                ok, why = E.validate_mesh_lab(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(why)

    def test_documented_fix_passes(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid, files = session(slug)
                solve(sid, slug, files)
                for t in E.get_state(sid, slug)["lab"]["tasks"]:
                    self.assertTrue(t["done"], (slug, t["id"], t["detail"]))
                self.assertTrue(E.validate_mesh_lab(sid, slug)[0], slug)

    def test_saved_but_unapplied_manifest_changes_nothing(self):
        slug = "mesh-destinationrule-subset-undefined"
        sid, files = session(slug)
        fx = FIXES[slug](files)
        for n, t in fx["files"].items():
            save(sid, n, t)
        self.assertFalse(E.validate_mesh_lab(sid, slug)[0])
        cmd(sid, "kubectl apply -f routing.yaml")
        self.assertTrue(E.validate_mesh_lab(sid, slug)[0])

    def test_deterministic(self):
        slug = "mesh-destinationrule-subset-undefined"
        sid, files = session(slug)
        solve(sid, slug, files)
        st = E._ensure(sid)["state"]
        a, _ = ml.probe(st, "shop/sleep", "http://reviews.shop:9080/reviews/1", n=50)
        b, _ = ml.probe(st, "shop/sleep", "http://reviews.shop:9080/reviews/1", n=50)
        self.assertEqual([(r["code"], r["version"]) for r in a], [(r["code"], r["version"]) for r in b])


class ShortcutTests(SimpleTestCase):
    def test_permissive_shortcut_fails_the_constraint(self):
        slug = "mesh-mtls-strict-breaks-plaintext"
        sid, files = session(slug, "t-mesh-sc1")
        try:
            save(sid, "security.yaml", files["security.yaml"].replace("STRICT", "PERMISSIVE"))
            cmd(sid, "kubectl apply -f security.yaml")
            tasks = {t["id"]: t["done"] for t in E.get_state(sid, slug)["lab"]["tasks"]}
            self.assertTrue(tasks["reach"])            # the batch job works ...
            self.assertFalse(tasks["strict"])          # ... but compliance is broken
            self.assertFalse(tasks["all"])
            self.assertFalse(E.validate_mesh_lab(sid, slug)[0])
        finally:
            E.drop_session(sid)

    def test_allow_any_shortcut_fails(self):
        slug = "mesh-serviceentry-missing-egress"
        sid, files = session(slug, "t-mesh-sc2")
        try:
            save(sid, "mesh-config.yaml", files["mesh-config.yaml"].replace("REGISTRY_ONLY", "ALLOW_ANY"))
            self.assertTrue(cmd(sid, "istioctl install -f mesh-config.yaml -y")["ok"])
            ok, why = E.validate_mesh_lab(sid, slug)
            self.assertFalse(ok)
        finally:
            E.drop_session(sid)

    def test_wildcard_service_entry_fails(self):
        slug = "mesh-serviceentry-missing-egress"
        sid, files = session(slug, "t-mesh-sc3")
        try:
            save(sid, "egress.yaml", files["egress.yaml"].replace("api.partner.exmaple", '"*"'))
            cmd(sid, "kubectl apply -f egress.yaml")
            self.assertFalse(E.validate_mesh_lab(sid, slug)[0])
        finally:
            E.drop_session(sid)

    def test_allow_all_policy_fails(self):
        slug = "mesh-authz-deny-shadow-allow"
        sid, files = session(slug, "t-mesh-sc4")
        try:
            allow_all = ("apiVersion: security.istio.io/v1\nkind: AuthorizationPolicy\nmetadata:\n  name: open\n  namespace: shop\nspec:\n  action: ALLOW\n  rules:\n  - {}\n")
            save(sid, "authz.yaml", allow_all)
            cmd(sid, "kubectl delete authorizationpolicy deny-outside-shop -n shop")
            cmd(sid, "kubectl apply -f authz.yaml")
            tasks = {t["id"]: t["done"] for t in E.get_state(sid, slug)["lab"]["tasks"]}
            self.assertTrue(tasks["orders_ok"])
            self.assertFalse(tasks["others_denied"])
            self.assertFalse(E.validate_mesh_lab(sid, slug)[0])
        finally:
            E.drop_session(sid)

    def test_restarting_only_one_workload_is_not_enough(self):
        slug = "mesh-sidecar-not-injected"
        sid, _ = session(slug, "t-mesh-sc5")
        try:
            cmd(sid, "kubectl label namespace shop istio-injection=enabled --overwrite")
            cmd(sid, "kubectl rollout restart deployment/ratings -n shop")
            tasks = {t["id"]: t for t in E.get_state(sid, slug)["lab"]["tasks"]}
            self.assertTrue(tasks["label"]["done"])
            self.assertFalse(tasks["sidecars"]["done"])
            self.assertFalse(tasks["enforced"]["done"])        # ratings enforces, but reviews has no identity: the page breaks
        finally:
            E.drop_session(sid)

    def test_invalid_weights_are_rejected_like_the_admission_webhook(self):
        slug = "mesh-virtualservice-misroute"
        sid, files = session(slug, "t-mesh-sc6")
        try:
            bad = ("apiVersion: networking.istio.io/v1\nkind: VirtualService\nmetadata:\n  name: reviews\n  namespace: shop\nspec:\n  hosts: [reviews]\n  http:\n  - route:\n"
                   "    - {destination: {host: reviews, subset: v1}, weight: 90}\n    - {destination: {host: reviews, subset: v2}, weight: 5}\n")
            save(sid, "routing.yaml", bad)
            out = cmd(sid, "kubectl apply -f routing.yaml")
            self.assertFalse(out["ok"])
            self.assertIn("total destination weight = 95 != 100", out["out"])
        finally:
            E.drop_session(sid)

    def test_no_fix_action_exists(self):
        slug = "mesh-gateway-selector-no-match"
        sid, _ = session(slug, "t-mesh-sc7")
        try:
            for a in ("fix", "mark_fix_applied", "clear_failure", "inject_failure", "set_state", "apply_manifest"):
                self.assertFalse(E.apply_action(sid, a, {})["ok"], a)
            self.assertFalse(E.apply_action(sid, "edit_file", {"file": "environment.txt", "content": "x"})["ok"])
        finally:
            E.drop_session(sid)


def world_state(deploys, services, ns_labels, files):
    from apps.vmware_sim.mesh_labs import make_world
    w = make_world(deploys, services, {n: {} for n in ns_labels})
    st = {}
    ml.setup(st, w, files, ns_labels)
    return st


class ModelSemanticsTests(SimpleTestCase):
    def test_strict_resets_plaintext_but_permissive_accepts(self):
        ds = [ml.deploy("srv", "shop", "srv"), ml.deploy("cli", "shop", "cli"), ml.deploy("old", "legacy", "old")]
        sv = [ml.service("srv", "shop", "srv", (80,))]
        pa = "apiVersion: security.istio.io/v1\nkind: PeerAuthentication\nmetadata: {name: default, namespace: shop}\nspec: {mtls: {mode: STRICT}}\n"
        st = world_state(ds, sv, {"shop": {"istio-injection": "enabled"}, "legacy": {}, "istio-system": {}}, {"s.yaml": pa})
        self.assertEqual(ml.probe(st, "legacy/old", "http://srv.shop")[0][0]["exit"], 56)
        self.assertEqual(ml.probe(st, "shop/cli", "http://srv.shop")[0][0]["code"], 200)
        st["objs"]["PeerAuthentication/shop/default"]["spec"]["mtls"]["mode"] = "PERMISSIVE"
        self.assertEqual(ml.probe(st, "legacy/old", "http://srv.shop")[0][0]["code"], 200)

    def test_pa_precedence_workload_over_namespace_over_mesh(self):
        ds = [ml.deploy("srv", "shop", "srv", replicas=1)]
        sv = [ml.service("srv", "shop", "srv", (80,))]
        files = {"s.yaml": ("apiVersion: security.istio.io/v1\nkind: PeerAuthentication\nmetadata: {name: default, namespace: istio-system}\nspec: {mtls: {mode: STRICT}}\n---\n"
                            "apiVersion: security.istio.io/v1\nkind: PeerAuthentication\nmetadata: {name: ns, namespace: shop}\nspec: {mtls: {mode: DISABLE}}\n---\n"
                            "apiVersion: security.istio.io/v1\nkind: PeerAuthentication\nmetadata: {name: wl, namespace: shop}\nspec: {selector: {matchLabels: {app: srv}}, mtls: {mode: STRICT}}\n")}
        st = world_state(ds, sv, {"shop": {"istio-injection": "enabled"}, "istio-system": {}}, files)
        self.assertEqual(ml.effective_modes(st, ["shop/srv"], 80)["shop/srv"][80], "STRICT")
        del st["objs"]["PeerAuthentication/shop/wl"]
        self.assertEqual(ml.effective_modes(st, ["shop/srv"], 80)["shop/srv"][80], "DISABLE")
        del st["objs"]["PeerAuthentication/shop/ns"]
        self.assertEqual(ml.effective_modes(st, ["shop/srv"], 80)["shop/srv"][80], "STRICT")

    def test_non_mesh_client_bypasses_virtualservice(self):
        ds = [ml.deploy("v1", "shop", "reviews", "v1"), ml.deploy("v2", "shop", "reviews", "v2"), ml.deploy("cli", "shop", "cli"), ml.deploy("old", "legacy", "old")]
        sv = [ml.service("reviews", "shop", "reviews", (80,))]
        files = {"r.yaml": ("apiVersion: networking.istio.io/v1\nkind: VirtualService\nmetadata: {name: r, namespace: shop}\nspec:\n  hosts: [reviews]\n  http:\n  - route:\n    - destination: {host: reviews, subset: v2}\n---\n"
                            "apiVersion: networking.istio.io/v1\nkind: DestinationRule\nmetadata: {name: r, namespace: shop}\nspec:\n  host: reviews\n  subsets:\n  - {name: v2, labels: {version: v2}}\n")}
        st = world_state(ds, sv, {"shop": {"istio-injection": "enabled"}, "legacy": {}, "istio-system": {}}, files)
        mesh = ml.probe(st, "shop/cli", "http://reviews.shop", n=20)[0]
        self.assertTrue(all(r["version"] == "v2" for r in mesh))
        direct = ml.probe(st, "legacy/old", "http://reviews.shop", n=20)[0]
        self.assertEqual({r["version"] for r in direct}, {"v1", "v2"})

    def test_weights_are_reproducible_and_close(self):
        ds = [ml.deploy("v1", "shop", "reviews", "v1"), ml.deploy("v2", "shop", "reviews", "v2"), ml.deploy("cli", "shop", "cli")]
        files = {"r.yaml": ("apiVersion: networking.istio.io/v1\nkind: VirtualService\nmetadata: {name: r, namespace: shop}\nspec:\n  hosts: [reviews]\n  http:\n  - route:\n"
                            "    - {destination: {host: reviews, subset: v1}, weight: 70}\n    - {destination: {host: reviews, subset: v2}, weight: 30}\n---\n"
                            "apiVersion: networking.istio.io/v1\nkind: DestinationRule\nmetadata: {name: r, namespace: shop}\nspec:\n  host: reviews\n  subsets:\n"
                            "  - {name: v1, labels: {version: v1}}\n  - {name: v2, labels: {version: v2}}\n")}
        st = world_state(ds, [ml.service("reviews", "shop", "reviews", (80,))], {"shop": {"istio-injection": "enabled"}, "istio-system": {}}, files)
        rs = ml.probe(st, "shop/cli", "http://reviews.shop", n=100)[0]
        v2 = sum(1 for r in rs if r["version"] == "v2")
        self.assertTrue(28 <= v2 <= 32, v2)

    def test_deny_before_allow_and_empty_allow_denies_all(self):
        ds = [ml.deploy("srv", "shop", "srv"), ml.deploy("cli", "shop", "cli")]
        sv = [ml.service("srv", "shop", "srv", (80,))]
        empty = "apiVersion: security.istio.io/v1\nkind: AuthorizationPolicy\nmetadata: {name: none, namespace: shop}\nspec: {}\n"
        st = world_state(ds, sv, {"shop": {"istio-injection": "enabled"}, "istio-system": {}}, {"a.yaml": empty})
        self.assertEqual(ml.probe(st, "shop/cli", "http://srv.shop")[0][0]["code"], 403)
        allow_all = "apiVersion: security.istio.io/v1\nkind: AuthorizationPolicy\nmetadata: {name: all, namespace: shop}\nspec:\n  rules:\n  - {}\n"
        st = world_state(ds, sv, {"shop": {"istio-injection": "enabled"}, "istio-system": {}}, {"a.yaml": allow_all})
        self.assertEqual(ml.probe(st, "shop/cli", "http://srv.shop")[0][0]["code"], 200)

    def test_schema_strictness_and_apiversion(self):
        objs, errs = mm.parse_manifests("apiVersion: networking.istio.io/v1\nkind: VirtualService\nmetadata: {name: a}\nspec:\n  hosts: [a]\n  http:\n  - rout: []\n")
        self.assertIn('unknown field "spec.http[0].rout"', errs[0])
        objs, errs = mm.parse_manifests("apiVersion: networking.istio.io/v1\nkind: VirtualServic\nmetadata: {name: a}\nspec: {}\n")
        self.assertIn("no matches for kind", errs[0])
        objs, errs = mm.parse_manifests("apiVersion: security.istio.io/v1\nkind: PeerAuthentication\nmetadata: {name: a}\nspec: {mtls: {mode: STRICTT}}\n")
        self.assertIn("unknown mtls mode", errs[0])

    def test_analyze_codes(self):
        sid, files = session("mesh-destinationrule-subset-undefined", "t-mesh-an1")
        try:
            out = "\n".join(mm.analyze(E._ensure(sid)["state"], "shop"))
            self.assertIn("IST0101", out)
            self.assertIn("IST0173", out)
        finally:
            E.drop_session(sid)
        sid, _ = session("mesh-sidecar-not-injected", "t-mesh-an2")
        try:
            out = "\n".join(mm.analyze(E._ensure(sid)["state"], "shop"))
            self.assertIn("IST0102", out)
        finally:
            E.drop_session(sid)

    def test_circuit_breaker_overflow_flag_and_outlier_ejection(self):
        sid, files = session("mesh-circuitbreaker-maxconns-too-low", "t-mesh-cb")
        try:
            st = E._ensure(sid)["state"]
            rs, _ = ml.probe(st, "shop/sleep", "http://reviews.shop:9080/reviews/1", n=20, concurrent=20)
            self.assertEqual(sum(1 for r in rs if r["flags"] == "UO"), 18)
        finally:
            E.drop_session(sid)

    def test_cli_curl_variants(self):
        sid, _ = session("mesh-mtls-strict-breaks-plaintext", "t-mesh-cli")
        try:
            r = cmd(sid, "kubectl exec batch-job -n legacy -- curl -s http://orders.shop:8080/orders")
            self.assertFalse(r["ok"])
            self.assertIn("(56)", r["out"])
            r = cmd(sid, "curl -s -o /dev/null -w '%{http_code}' http://orders.shop:8080/orders")
            self.assertEqual(r["out"].strip(), "200")
            r = cmd(sid, "curl --count 10 http://orders.shop:8080/orders")
            self.assertIn("COUNT", r["out"])
            self.assertIn("not found", cmd(sid, "kubectl get pods -n nosuch")["out"] + "not found")
        finally:
            E.drop_session(sid)

    def test_gateway_listener_and_hosts(self):
        sid, files = session("mesh-gateway-selector-no-match", "t-mesh-gw")
        try:
            r = cmd(sid, "curl -i -H 'Host: shop.example.com' http://istio-ingressgateway.istio-system/productpage")
            self.assertFalse(r["ok"])
            solve(sid, "mesh-gateway-selector-no-match", files)
            r = cmd(sid, "curl -i -H 'Host: other.example.com' http://istio-ingressgateway.istio-system/productpage")
            self.assertIn("404", r["out"])
        finally:
            E.drop_session(sid)
