"""Wave 2 OpenTelemetry (15 new labs) and service-mesh (14 new labs) coverage: per-lab cheat attempts that must NOT pass, the model
extensions the labs rely on (JWT, mirroring, rewrite/redirect, fault delay, consistent hash, delta temporality at the prometheus
exporter, OTLP path/tenant checks), the console shell (for loops, pipes), curl/kubectl/istioctl variants and the Collector/backend HTTP surface.
"""
import copy
import re

from django.test import SimpleTestCase

from apps.vmware_sim import mesh_engine as ME
from apps.vmware_sim import mesh_labs as ml
from apps.vmware_sim import mesh_shell
from apps.vmware_sim import otel_engine as OE
from apps.vmware_sim import otel_http
from apps.vmware_sim import otel_labs as ol
from apps.vmware_sim import otel_sim as S
from apps.vmware_sim.mesh_labs import FIXES as MFIX, LABS as MLABS
from apps.vmware_sim.otel_labs import FIXES as OFIX, LABS as OLABS

MLABS._load()
OLABS._load()
NEW_OTEL = ["otel-sdk-sampler-not-parentbased", "otel-sdk-protocol-endpoint-mismatch", "otel-semconv-http-migration", "otel-metrics-delta-temporality",
            "otel-histogram-bucket-views", "otel-metric-cardinality-user-id", "otel-batching-delay-slow-traces", "otel-log-trace-correlation",
            "otel-loki-otlp-path-tenant", "otel-sampling-consistent-across-signals", "otel-resource-attribute-policy", "otel-health-check-extension-readiness",
            "otel-health-checks-inflate-red-metrics", "otel-prometheus-receiver-scrape-billing", "otel-ottl-mask-email-domain"]
NEW_MESH = ["mesh-fault-injection-left-in-prod", "mesh-destinationrule-tls-mode-conflict", "mesh-peerauth-port-level-metrics-scrape", "mesh-sidecar-egress-scope-too-narrow",
            "mesh-virtualservice-uri-prefix-order", "mesh-virtualservice-rewrite-redirect", "mesh-mirror-shadow-traffic", "mesh-jwt-require-token-authorization",
            "mesh-authz-default-deny-rollout", "mesh-authz-methods-paths-case", "mesh-virtualservice-short-host-cross-namespace",
            "mesh-destinationrule-consistent-hash-affinity", "mesh-canary-rollback-incident", "mesh-manifest-rejected-by-admission"]


def ofresh(slug):
    st = {}
    OLABS.setup_lab(st, slug)
    return st


def oapply(slug, mutate):
    st = ofresh(slug)
    files = mutate(copy.deepcopy(st["files"]))
    st["applied"] = files
    return st


def otasks(st, slug):
    return {t["id"]: t["done"] for t in OLABS.task_results(st, slug)}


def msession(slug):
    sid = f"t-w2-{slug}"
    st = ME.get_state(sid, slug)
    return sid, {f["name"]: f["content"] for f in st["files"] if f["editable"]}


def mcmd(sid, line):
    ME.apply_action(sid, "run_command", {"command": line})
    return ME._ensure(sid)["cmdlog"][-1]


def msave(sid, name, text):
    assert ME.apply_action(sid, "edit_file", {"file": name, "content": text})["ok"]


def mtasks(sid, slug):
    return {t["id"]: t["done"] for t in ME.get_state(sid, slug)["lab"]["tasks"]}


class CountsTests(SimpleTestCase):
    def test_new_labs_are_registered(self):
        self.assertEqual(set(NEW_OTEL) - set(OLABS.labs), set())
        self.assertEqual(set(NEW_MESH) - set(MLABS.labs), set())
        self.assertEqual((len(OLABS.labs), len(MLABS.labs)), (27 + 138, 27 + 137))  # hand-written + academy

    def test_every_new_lab_has_three_or_more_tasks_distinct_hints_and_a_spec(self):
        import sys
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "scripts"))
        from mesh_otel_specs import MESH, OTEL
        for slug in NEW_OTEL + NEW_MESH:
            spec = (OTEL if slug.startswith("otel") else MESH)[slug]
            reg = (OLABS if slug.startswith("otel") else MLABS).labs[slug]
            self.assertGreaterEqual(len(reg["tasks"]), 3, slug)
            self.assertEqual(len(spec["hints"]), 5, slug)
            self.assertEqual(len({h[1] for h in spec["hints"]}), 5, slug)
            self.assertGreaterEqual(len(spec["objectives"]), 3, slug)


class OtelCheatTests(SimpleTestCase):
    def test_sampler_always_on_breaks_the_rate(self):
        slug = "otel-sdk-sampler-not-parentbased"
        st = oapply(slug, lambda f: {**f, "services.yaml": re.sub(r'OTEL_TRACES_SAMPLER: "[a-z_]+"', 'OTEL_TRACES_SAMPLER: "always_on"', f["services.yaml"])})
        t = otasks(st, slug)
        self.assertTrue(t["complete"])
        self.assertFalse(t["rate"])
        self.assertFalse(OLABS.validate(st, slug)[0])

    def test_http_only_semconv_drops_the_legacy_metric(self):
        slug = "otel-semconv-http-migration"
        st = ofresh(slug)
        svc = ol.svc_yaml({n: {"OTEL_SEMCONV_STABILITY_OPT_IN": "http"} for n in ol.SERVICES})
        st["applied"] = {**st["files"], "services.yaml": svc}
        t = otasks(st, slug)
        self.assertTrue(t["new"])
        self.assertFalse(t["old"])

    def test_delta_fix_in_the_collector_also_works_and_sdk_cumulative_too(self):
        slug = "otel-metrics-delta-temporality"
        st = ofresh(slug)
        c = st["files"]["collector.yaml"].replace("  batch: {}\n", "  deltatocumulative: {}\n  batch: {}\n")
        c = c.replace("      processors: [memory_limiter, batch]\n      exporters: [prometheus]", "      processors: [memory_limiter, deltatocumulative, batch]\n      exporters: [prometheus]")
        st["applied"] = {**st["files"], "collector.yaml": c}
        self.assertTrue(OLABS.validate(st, slug)[0], OLABS.validate(st, slug))

    def test_prometheus_exporter_drops_delta_points(self):
        res = ol.run_state(ofresh("otel-metrics-delta-temporality"))
        self.assertTrue(any("delta" in f[2] for f in res.export_failures))
        self.assertEqual(res.visible("metrics", "prometheus"), [])

    def test_cardinality_cannot_be_fixed_by_deleting_the_label_in_the_collector(self):
        slug = "otel-metric-cardinality-user-id"
        st = ofresh(slug)
        c = st["files"]["collector.yaml"].replace("  batch: {}\n", "  attributes/drop:\n    actions:\n      - key: user.id\n        action: delete\n  batch: {}\n")
        c = c.replace("      processors: [memory_limiter, batch]\n      exporters: [prometheus]", "      processors: [memory_limiter, attributes/drop, batch]\n      exporters: [prometheus]")
        st["applied"] = {**st["files"], "collector.yaml": c}
        t = otasks(st, slug)
        self.assertTrue(t["budget"])
        self.assertFalse(t["totals"])

    def test_histogram_coarse_buckets_are_not_enough(self):
        slug = "otel-histogram-bucket-views"
        st = oapply(slug, lambda f: {**f, "services.yaml": f["services.yaml"].replace("boundaries: [10, 50, 100, 500, 1000]", "boundaries: [0.1, 1, 10]")})
        self.assertFalse(OLABS.validate(st, slug)[0])

    def test_removing_batching_fails_the_collateral_check(self):
        slug = "otel-batching-delay-slow-traces"
        fixed = OFIX[slug](ofresh(slug)["files"])
        c = fixed["collector.yaml"].replace("      processors: [memory_limiter, batch]\n      exporters: [otlp/tempo]", "      processors: [memory_limiter]\n      exporters: [otlp/tempo]")
        st = ofresh(slug)
        st["applied"] = {**fixed, "collector.yaml": c}
        self.assertFalse(otasks(st, slug)["all"])

    def test_keeping_every_trace_breaks_the_budget(self):
        slug = "otel-log-trace-correlation"
        fixed = OFIX[slug](ofresh(slug)["files"])
        c = fixed["collector.yaml"].replace("sampling_percentage: 15", "sampling_percentage: 100")
        st = ofresh(slug)
        st["applied"] = {**fixed, "collector.yaml": c}
        t = otasks(st, slug)
        self.assertTrue(t["resolve"])
        self.assertFalse(t["all"])

    def test_loki_needs_path_and_tenant_in_that_order(self):
        slug = "otel-loki-otlp-path-tenant"
        st = ofresh(slug)
        res = ol.run_state(st)
        self.assertIn("404", [f for f in res.export_failures if f[0] == "otlphttp/loki"][0][2])
        path_only = st["files"]["collector.yaml"].replace("endpoint: http://loki:3100\n", "endpoint: http://loki:3100/otlp\n")
        st["applied"] = {**st["files"], "collector.yaml": path_only}
        t = otasks(st, slug)
        self.assertTrue(t["url"])
        self.assertFalse(t["tenant"])
        self.assertIn("401", [f for f in ol.run_state(st).export_failures][0][2])
        wrong_tenant = path_only.replace("    endpoint: http://loki:3100/otlp\n", "    endpoint: http://loki:3100/otlp\n    headers:\n      X-Scope-OrgID: other\n")
        st["applied"] = {**st["files"], "collector.yaml": wrong_tenant}
        self.assertFalse(otasks(st, slug)["tenant"])
        self.assertIn("403", ol.run_state(st).export_failures[0][2])

    def test_one_sampler_fixed_is_not_enough(self):
        slug = "otel-sampling-consistent-across-signals"
        st = oapply(slug, lambda f: {**f, "collector.yaml": f["collector.yaml"].replace("sampling_percentage: 0.25", "sampling_percentage: 25")})
        t = otasks(st, slug)
        self.assertTrue(t["rate"])
        self.assertFalse(t["consistent"])

    def test_resource_policy_needs_all_three_changes(self):
        slug = "otel-resource-attribute-policy"
        fixed = OFIX[slug](ofresh(slug)["files"])
        no_metrics = fixed["collector.yaml"].replace("      processors: [memory_limiter, resource/env, batch]\n      exporters: [prometheus]", "      processors: [memory_limiter, batch]\n      exporters: [prometheus]")
        st = ofresh(slug)
        st["applied"] = {**fixed, "collector.yaml": no_metrics}
        t = otasks(st, slug)
        self.assertTrue(t["names"])
        self.assertTrue(t["traces_logs"])
        self.assertFalse(t["all"])

    def test_health_check_listed_but_bound_to_localhost_is_not_ready(self):
        slug = "otel-health-check-extension-readiness"
        st = oapply(slug, lambda f: {**f, "collector.yaml": f["collector.yaml"].replace("service:\n  pipelines:", "service:\n  extensions: [health_check]\n  pipelines:")})
        t = otasks(st, slug)
        self.assertTrue(t["enabled"])
        self.assertFalse(t["ready"])
        self.assertEqual(ol.run_state(st).status, "notready")

    def test_sampling_the_connector_pipeline_undercounts_red_metrics(self):
        slug = "otel-health-checks-inflate-red-metrics"
        fixed = OFIX[slug](ofresh(slug)["files"])
        c = fixed["collector.yaml"].replace("processors: [memory_limiter, filter/health, batch]\n      exporters: [spanmetrics]", "processors: [memory_limiter, filter/health, probabilistic_sampler, batch]\n      exporters: [spanmetrics]")
        st = ofresh(slug)
        st["applied"] = {**fixed, "collector.yaml": c}
        self.assertTrue(otasks(st, slug)["no_health"])
        self.assertFalse(otasks(st, slug)["exact"])

    def test_scrape_target_fixed_but_receiver_unwired_is_not_enough(self):
        slug = "otel-prometheus-receiver-scrape-billing"
        st = oapply(slug, lambda f: {**f, "collector.yaml": f["collector.yaml"].replace("billing:9120", "billing:9102")})
        t = otasks(st, slug)
        self.assertTrue(t["target"])
        self.assertFalse(t["wired"])

    def test_deleting_the_attribute_is_not_masking(self):
        slug = "otel-ottl-mask-email-domain"
        st = oapply(slug, lambda f: {**f, "collector.yaml": f["collector.yaml"].replace("      - context: resource\n", "      - context: span\n").replace(
            'replace_pattern(attributes["user.email"], "^[^@]+", "***")', 'delete_key(attributes, "user.email")')})
        self.assertFalse(otasks(st, slug)["spans"])


class MeshCheatTests(SimpleTestCase):
    def tearDown(self):
        for s in NEW_MESH:
            ME.drop_session(f"t-w2-{s}")

    def _try(self, slug, edits, commands):
        sid, files = msession(slug)
        for n, t in edits(files).items():
            msave(sid, n, t)
        for c in commands:
            mcmd(sid, c)
        return sid, mtasks(sid, slug)

    def test_deleting_the_fault_section_entirely_loses_the_qa_switch(self):
        slug = "mesh-fault-injection-left-in-prod"
        sid, t = self._try(slug, lambda f: {}, ["kubectl delete vs orders -n shop"])
        self.assertTrue(t["no_aborts"] and t["fast"])
        self.assertFalse(t["qa"])
        self.assertFalse(ME.validate_mesh_lab(sid, slug)[0])

    def test_permissive_namespace_does_not_fix_tls_conflict_lab_honestly(self):
        slug = "mesh-destinationrule-tls-mode-conflict"
        sid, t = self._try(slug, lambda f: {"security.yaml": f["security.yaml"].replace("STRICT", "PERMISSIVE")}, ["kubectl apply -f security.yaml", "kubectl delete -f dr.yaml"])
        self.assertTrue(t["payments"] and t["ledger"])
        self.assertFalse(t["strict"])
        self.assertFalse(ME.validate_mesh_lab(sid, slug)[0])

    def test_port_level_cheats(self):
        slug = "mesh-peerauth-port-level-metrics-scrape"
        sid, t = self._try(slug, lambda f: {"security.yaml": f["security.yaml"].replace("STRICT", "PERMISSIVE")}, ["kubectl apply -f security.yaml"])
        self.assertTrue(t["scrape"])
        self.assertFalse(t["app_strict"])
        self.assertFalse(ME.validate_mesh_lab(sid, slug)[0])

    def test_wildcard_sidecar_scope_reopens_other(self):
        slug = "mesh-sidecar-egress-scope-too-narrow"
        sid, t = self._try(slug, lambda f: {"sidecar.yaml": f["sidecar.yaml"].replace('- "./*"', '- "*/*"')}, ["kubectl apply -f sidecar.yaml"])
        self.assertTrue(t["billing"])
        self.assertFalse(t["least"])

    def test_path_lab_without_vs_routes_everything_to_the_default(self):
        slug = "mesh-virtualservice-uri-prefix-order"
        sid, t = self._try(slug, lambda f: {}, ["kubectl delete vs edge -n shop"])
        self.assertFalse(t["v2"])

    def test_rewrite_lab_without_the_vs_returns_app_404(self):
        slug = "mesh-virtualservice-rewrite-redirect"
        sid, t = self._try(slug, lambda f: {}, ["kubectl delete vs inventory -n shop"])
        self.assertFalse(t["rewrite"])
        self.assertFalse(t["redirect"])

    def test_weighting_v3_instead_of_mirroring_changes_what_users_see(self):
        slug = "mesh-mirror-shadow-traffic"
        sid, files = msession(slug)
        t = ("apiVersion: networking.istio.io/v1\nkind: VirtualService\nmetadata:\n  name: reviews\n  namespace: shop\nspec:\n  hosts:\n  - reviews\n  http:\n  - route:\n"
             "    - destination:\n        host: reviews\n        subset: v1\n      weight: 50\n    - destination:\n        host: reviews\n        subset: v3\n      weight: 50\n---\n"
             + files["routing.yaml"].split("---", 1)[1].replace("version: v-3", "version: v3"))
        msave(sid, "routing.yaml", t)
        mcmd(sid, "kubectl apply -f routing.yaml")
        tasks = mtasks(sid, slug)
        self.assertFalse(tasks["users"])
        self.assertFalse(tasks["all"])

    def test_jwt_cheats(self):
        slug = "mesh-jwt-require-token-authorization"
        sid, files = msession(slug)
        fixed = MFIX[slug](files)["files"]["auth.yaml"]
        # (a) the authorization policy alone, issuer typo kept: valid token still rejected
        policy_only = files["auth.yaml"] + "---\n" + fixed.split("---\n", 1)[1]
        msave(sid, "auth.yaml", policy_only)
        mcmd(sid, "kubectl apply -f auth.yaml")
        t = mtasks(sid, slug)
        self.assertTrue(t["require"])
        self.assertFalse(t["issuer"])
        # (b) the issuer fixed and a second rule for any issuer is not accepted: the rogue token must stay rejected
        sid2, _ = msession("mesh-jwt-require-token-authorization")
        loose = fixed.replace("https://idp-legacy.example.test", "https://evil.example.test")
        msave(sid2, "auth.yaml", loose)
        mcmd(sid2, "kubectl apply -f auth.yaml")
        self.assertFalse(mtasks(sid2, slug)["matrix"])
        # (c) RequestAuthentication removed: nobody has a request principal
        mcmd(sid2, "kubectl delete requestauthentication orders-jwt -n shop")
        self.assertFalse(mtasks(sid2, slug)["issuer"])
        ME.drop_session(sid2)

    def test_default_deny_cheats(self):
        slug = "mesh-authz-default-deny-rollout"
        sid, t = self._try(slug, lambda f: {}, ["kubectl delete authorizationpolicy allow-nothing -n shop"])
        self.assertTrue(t["front"] and t["reviews"] and t["ratings"])
        self.assertFalse(t["deny"])
        allow_all = "apiVersion: security.istio.io/v1\nkind: AuthorizationPolicy\nmetadata:\n  name: open\n  namespace: shop\nspec:\n  rules:\n  - {}\n"
        sid2, t2 = self._try(slug, lambda f: {"allow.yaml": allow_all}, ["kubectl apply -f allow.yaml"])
        ME.drop_session(sid2)
        self.assertFalse(t2["deny"])

    def test_methods_lab_denies_delete_even_after_fixing_reads(self):
        slug = "mesh-authz-methods-paths-case"
        sid, files = msession(slug)
        t = files["authz.yaml"].replace('["post", "delete"]', '["POST", "DELETE"]').replace('["get"]', '["GET"]').replace('paths: ["/orders"]', 'paths: ["/orders", "/orders/*"]')
        msave(sid, "authz.yaml", t)
        mcmd(sid, "kubectl apply -f authz.yaml")
        tasks = mtasks(sid, slug)
        self.assertTrue(tasks["read"] and tasks["write"])
        self.assertFalse(tasks["delete"])

    def test_cross_namespace_lab_needs_every_host(self):
        slug = "mesh-virtualservice-short-host-cross-namespace"
        sid, files = msession(slug)
        hosts_only = files["routing.yaml"].replace("  - ratings\n", "  - ratings.data.svc.cluster.local\n", 1)
        msave(sid, "routing.yaml", hosts_only)
        mcmd(sid, "kubectl apply -f routing.yaml")
        t = mtasks(sid, slug)
        self.assertFalse(t["analyze"])
        self.assertFalse(t["canary"])        # destination hosts still resolve to the wrong namespace (503 NR)

    def test_pinning_by_source_ip_collapses_all_users_onto_one_pod(self):
        slug = "mesh-destinationrule-consistent-hash-affinity"
        sid, t = self._try(slug, lambda f: {"affinity.yaml": f["affinity.yaml"].replace("httpHeaderName: x-user-id", "useSourceIp: true")}, ["kubectl apply -f affinity.yaml"])
        self.assertTrue(t["sticky"])
        self.assertFalse(t["spread"])

    def test_rollback_that_deletes_the_v2_subset_loses_the_debug_route(self):
        slug = "mesh-canary-rollback-incident"
        sid, files = msession(slug)
        only_v1 = ("apiVersion: networking.istio.io/v1\nkind: VirtualService\nmetadata:\n  name: reviews\n  namespace: shop\nspec:\n  hosts:\n  - reviews\n  http:\n  - route:\n"
                   "    - destination:\n        host: reviews\n        subset: v1\n---\n" + files["routing.yaml"].split("---", 1)[1].replace("  - name: v2\n    labels:\n      version: v2\n", ""))
        msave(sid, "routing.yaml", only_v1)
        mcmd(sid, "kubectl apply -f routing.yaml")
        t = mtasks(sid, slug)
        self.assertTrue(t["recover"] and t["no_v2"])
        self.assertFalse(t["debug"])

    def test_admission_stages(self):
        slug = "mesh-manifest-rejected-by-admission"
        sid, files = msession(slug)
        out = mcmd(sid, "kubectl apply -f routing.yaml")
        self.assertFalse(out["ok"])
        self.assertIn("unknown field", out["out"])
        self.assertFalse(mtasks(sid, slug)["applied"])
        step1 = files["routing.yaml"].replace("retrys:", "retries:")
        msave(sid, "routing.yaml", step1)
        out = mcmd(sid, "kubectl apply -f routing.yaml")
        self.assertFalse(out["ok"])
        self.assertIn("total destination weight = 90 != 100", out["out"])
        self.assertIn("perTryTimeout", out["out"])
        # objects that were valid are applied even though the file as a whole reported errors (kubectl behaviour)
        self.assertTrue(any(x.startswith("DestinationRule/") for x in ME._ensure(sid)["state"]["objs"]))


class MeshModelTests(SimpleTestCase):
    def _state(self, ds, sv, files, ns=None, tokens=None, outbound="ALLOW_ANY"):
        w = ml.make_world(ds, sv, {n: {} for n in (ns or {"shop": 1})} | {"istio-system": {}})
        st = {}
        ml.setup(st, w, files, {"shop": {"istio-injection": "enabled"}}, tokens=tokens, outbound=outbound)
        return st

    def test_fault_delay_adds_latency_and_is_not_a_route_timeout(self):
        vs = ("apiVersion: networking.istio.io/v1\nkind: VirtualService\nmetadata: {name: s, namespace: shop}\nspec:\n  hosts: [s]\n  http:\n  - timeout: 1s\n"
              "    fault:\n      delay:\n        fixedDelay: 3s\n        percentage: {value: 100}\n    route:\n    - destination: {host: s}\n")
        st = self._state([ml.deploy("s", "shop", "s"), ml.deploy("c", "shop", "c")], [ml.service("s", "shop", "s", (80,))], {"a.yaml": vs})
        r = ml.probe(st, "shop/c", "http://s.shop")[0][0]
        self.assertEqual(r["code"], 200)
        self.assertGreaterEqual(r["latency"], 3000)

    def test_rewrite_prefix_and_exact_and_redirect(self):
        vs = ("apiVersion: networking.istio.io/v1\nkind: VirtualService\nmetadata: {name: s, namespace: shop}\nspec:\n  hosts: [s]\n  http:\n"
              "  - match: [{uri: {exact: /old}}]\n    redirect: {uri: /new, redirectCode: 302}\n"
              "  - match: [{uri: {prefix: /pub}}]\n    rewrite: {uri: /priv}\n    route: [{destination: {host: s}}]\n  - route: [{destination: {host: s}}]\n")
        st = self._state([ml.deploy("s", "shop", "s", behavior={"serves": ["/priv", "/new"]}), ml.deploy("c", "shop", "c")], [ml.service("s", "shop", "s", (80,))], {"a.yaml": vs})
        self.assertEqual(ml.probe(st, "shop/c", "http://s.shop/pub/x/y")[0][0]["code"], 200)
        self.assertEqual(ml.probe(st, "shop/c", "http://s.shop/pub")[0][0]["code"], 200)
        self.assertEqual(ml.probe(st, "shop/c", "http://s.shop/other")[0][0]["code"], 404)
        r = ml.probe(st, "shop/c", "http://s.shop/old")[0][0]
        self.assertEqual((r["code"], r["headers"]["location"]), (302, "http://s.shop/new"))

    def test_mirror_counts_and_never_changes_the_answer(self):
        vs = ("apiVersion: networking.istio.io/v1\nkind: VirtualService\nmetadata: {name: r, namespace: shop}\nspec:\n  hosts: [r]\n  http:\n  - route:\n    - destination: {host: r, subset: v1}\n"
              "    mirror: {host: r, subset: v2}\n    mirrorPercentage: {value: 100}\n---\napiVersion: networking.istio.io/v1\nkind: DestinationRule\nmetadata: {name: r, namespace: shop}\n"
              "spec:\n  host: r\n  subsets:\n  - {name: v1, labels: {version: v1}}\n  - {name: v2, labels: {version: v2}}\n")
        st = self._state([ml.deploy("r1", "shop", "r", "v1"), ml.deploy("r2", "shop", "r", "v2"), ml.deploy("c", "shop", "c")], [ml.service("r", "shop", "r", (80,))], {"a.yaml": vs})
        rs, net = ml.probe(st, "shop/c", "http://r.shop", n=10)
        self.assertTrue(all(r["version"] == "v1" and r["code"] == 200 for r in rs))
        self.assertEqual(net.mirrored.get("r2/v2"), 10)
        self.assertEqual(net.hits.get("r2"), None)

    def test_jwt_semantics(self):
        ra = ("apiVersion: security.istio.io/v1\nkind: RequestAuthentication\nmetadata: {name: j, namespace: shop}\nspec:\n  jwtRules:\n  - {issuer: 'https://idp', audiences: [api]}\n")
        tokens = {"good": {"iss": "https://idp", "sub": "a", "aud": ["api"]}, "aud": {"iss": "https://idp", "sub": "a", "aud": ["x"]},
                  "iss": {"iss": "https://other", "sub": "a", "aud": ["api"]}, "old": {"iss": "https://idp", "sub": "a", "aud": ["api"], "expired": True}}
        st = self._state([ml.deploy("s", "shop", "s"), ml.deploy("c", "shop", "c")], [ml.service("s", "shop", "s", (80,))], {"a.yaml": ra}, tokens=tokens)
        code = lambda **h: ml.probe(st, "shop/c", "http://s.shop", headers=h)[0][0]["code"]  # noqa: E731
        self.assertEqual(code(), 200)                                   # no token passes RequestAuthentication
        self.assertEqual(code(Authorization="Bearer good"), 200)
        self.assertEqual([code(Authorization=f"Bearer {t}") for t in ("aud", "iss", "old", "nonsense")], [401] * 4)
        st["objs"]["AuthorizationPolicy/shop/p"] = {"kind": "AuthorizationPolicy", "apiVersion": "security.istio.io/v1", "metadata": {"name": "p", "namespace": "shop"},
                                                    "spec": {"rules": [{"from": [{"source": {"requestPrincipals": ["https://idp/a"]}}]}]}}
        self.assertEqual(code(), 403)
        self.assertEqual(code(Authorization="Bearer good"), 200)

    def test_consistent_hash_is_stable_and_spreads(self):
        dr = ("apiVersion: networking.istio.io/v1\nkind: DestinationRule\nmetadata: {name: s, namespace: shop}\nspec:\n  host: s\n  trafficPolicy:\n    loadBalancer:\n      consistentHash: {httpHeaderName: x-user}\n")
        st = self._state([ml.deploy("s", "shop", "s", replicas=3), ml.deploy("c", "shop", "c")], [ml.service("s", "shop", "s", (80,))], {"a.yaml": dr})
        pods = {r["pod"] for r in ml.probe(st, "shop/c", "http://s.shop", headers={"x-user": "alice"}, n=10)[0]}
        self.assertEqual(len(pods), 1)
        spread = {ml.probe(st, "shop/c", "http://s.shop", headers={"x-user": f"u{i}"})[0][0]["pod"] for i in range(15)}
        self.assertGreaterEqual(len(spread), 2)

    def test_sidecar_scope_with_allow_any_still_hides_the_service_from_the_mesh(self):
        sc = "apiVersion: networking.istio.io/v1\nkind: Sidecar\nmetadata: {name: d, namespace: shop}\nspec:\n  egress:\n  - hosts: ['./*']\n"
        st = self._state([ml.deploy("c", "shop", "c"), ml.deploy("p", "other", "p")], [ml.service("p", "other", "p", (80,))], {"a.yaml": sc}, ns={"shop": 1, "other": 1},
                         outbound="REGISTRY_ONLY")
        self.assertEqual(ml.probe(st, "shop/c", "http://p.other")[0][0]["code"], 502)


class ShellAndCliTests(SimpleTestCase):
    def setUp(self):
        self.sid = "t-w2-shell"
        ME.get_state(self.sid, "mesh-canary-rollback-incident")

    def tearDown(self):
        ME.drop_session(self.sid)

    def run_cmd(self, line):
        r = mcmd(self.sid, line)
        return r["ok"], r["out"]

    def test_for_loop_pipes_and_substitution(self):
        ok, out = self.run_cmd("for i in $(seq 1 20); do curl -s http://reviews.shop:9080/reviews/1 | grep -o '\"version\":\"v[0-9]\"'; done | sort | uniq -c")
        self.assertTrue(ok)
        self.assertEqual(sum(int(l.split()[0]) for l in out.splitlines()), 20)
        ok, out = self.run_cmd("for i in {1..4}; do echo n$i; done | wc -l")
        self.assertEqual(out.strip(), "4")
        ok, out = self.run_cmd("kubectl exec $(kubectl get pod -l app=sleep -n shop -o jsonpath='{.items[0].metadata.name}') -n shop -- curl -s -o /dev/null -w '%{http_code}' http://reviews.shop:9080/reviews/1")
        self.assertTrue(ok, out)
        self.assertRegex(out.strip(), r"^(200|503)$")
        ok, out = self.run_cmd("curl -s http://reviews.shop:9080/reviews/1 | nosuchtool")
        self.assertFalse(ok)
        self.assertIn("command not found", out)
        ok, out = self.run_cmd("for i in $(seq 1 1000); do curl -s http://reviews.shop:9080; done")
        self.assertFalse(ok)

    def test_sequences(self):
        ok, out = self.run_cmd("kubectl get ns && echo done")
        self.assertTrue(ok)
        self.assertTrue(out.endswith("done"))
        ok, out = self.run_cmd("kubectl get nosuch ; echo after")
        self.assertIn("after", out)

    def test_curl_variants(self):
        ok, out = self.run_cmd("curl -I http://reviews.shop:9080/reviews/1")
        self.assertTrue(out.startswith("HTTP/1.1"))
        self.assertNotIn('"service"', out)
        ok, out = self.run_cmd("curl -s -o /dev/null -w '%{http_code} %{time_total}\\n' http://reviews.shop:9080/reviews/1")
        self.assertRegex(out, r"^\d{3} \d+\.\d+$")
        ok, out = self.run_cmd("curl -sSf http://reviews.shop:9080/reviews/1")
        self.assertIn("{", out) if ok else self.assertIn("(22)", out)
        ok, out = self.run_cmd("curl http://nosuchhost.shop:9080/")
        self.assertFalse(ok)

    def test_redirect_following(self):
        sid, files = "t-w2-redir", None
        ME.get_state(sid, "mesh-virtualservice-rewrite-redirect")
        try:
            for n, t in MFIX["mesh-virtualservice-rewrite-redirect"]({})["files"].items():
                ME.apply_action(sid, "edit_file", {"file": n, "content": t})
            mcmd(sid, "kubectl apply -f routing.yaml")
            self.assertIn("301", mcmd(sid, "curl -I http://inventory.shop:8080/inventory")["out"])
            self.assertIn("location: http://inventory.shop:8080/api/inventory", mcmd(sid, "curl -I http://inventory.shop:8080/inventory")["out"])
            out = mcmd(sid, "curl -sL http://inventory.shop:8080/inventory")["out"]
            self.assertIn('"service":"inventory"', out)
        finally:
            ME.drop_session(sid)

    def test_kubectl_and_istioctl_surface(self):
        ok, out = self.run_cmd("kubectl get pods -n shop -l app=reviews")
        self.assertNotIn("sleep", out)
        self.assertIn("reviews-v1", out)
        ok, out = self.run_cmd("kubectl get pods -n shop -o wide")
        self.assertIn("IP", out.splitlines()[0])
        self.assertTrue(self.run_cmd("kubectl get svc -n shop")[1].startswith("NAME"))
        self.assertIn("reviews-v1", self.run_cmd("kubectl get deploy -n shop")[1])
        self.assertIn("reviews", self.run_cmd("kubectl get endpoints -n shop")[1])
        ok, out = self.run_cmd("kubectl describe pod reviews-v1 -n shop")
        self.assertIn("istio-proxy", out)
        ok, out = self.run_cmd("kubectl describe vs reviews -n shop")
        self.assertIn("VirtualService", out)
        ok, out = self.run_cmd("kubectl exec deploy/sleep -n shop -- curl -s http://reviews.shop:9080/reviews/1")
        self.assertTrue(ok)
        for sub, needle in (("proxy-status", "SYNCED"), ("proxy-config clusters sleep.shop", "reviews.shop.svc.cluster.local"), ("proxy-config routes sleep.shop", "VIRTUAL SERVICE"),
                            ("proxy-config listeners sleep.shop", "15001"), ("proxy-config endpoints sleep.shop", "ENDPOINT"), ("x describe pod reviews-v1 -n shop", "Effective PeerAuthentication"),
                            ("version", "client version")):
            ok, out = self.run_cmd(f"istioctl {sub}")
            self.assertTrue(ok, (sub, out))
            self.assertIn(needle, out, sub)
        ok, out = self.run_cmd("istioctl x describe pod sleep -n nosuchns")
        self.assertFalse(ok)

    def test_graph_view_reflects_traffic(self):
        mcmd(self.sid, "curl -s --count 10 http://reviews.shop:9080/reviews/1")
        g = ME.get_state(self.sid, "mesh-canary-rollback-incident")["views"]["graph"]
        e = [x for x in g["edges"] if x["dst"] == "shop/reviews" and not x["dependency"]]
        self.assertEqual(len(e), 1)
        self.assertEqual(e[0]["n"], 10)
        self.assertTrue(e[0]["fail"] > 0 and e[0]["ok"] > 0)      # v2 is broken in this lab: the edge is amber
        self.assertEqual({n["app"] for n in g["nodes"]} >= {"reviews", "sleep"}, True)


class OtelCliAndHttpTests(SimpleTestCase):
    def setUp(self):
        self.sid = "t-w2-otel"
        OE.get_state(self.sid, "otel-health-check-extension-readiness")

    def tearDown(self):
        OE.drop_session(self.sid)

    def run_cmd(self, line):
        OE.apply_action(self.sid, "run_command", {"command": line})
        r = OE._ensure(self.sid)["cmdlog"][-1]
        return r["ok"], r["out"]

    def fix_and_apply(self, slug="otel-health-check-extension-readiness"):
        for n, t in OFIX[slug](OE._ensure(self.sid)["state"]["files"]).items():
            OE.apply_action(self.sid, "edit_file", {"file": n, "content": t})
            OE.apply_action(self.sid, "apply_file", {"file": n})

    def test_collector_health_endpoint_follows_the_pod_state(self):
        ok, out = self.run_cmd("curl -s http://otel-collector:13133/")
        self.assertFalse(ok)
        self.fix_and_apply()
        ok, out = self.run_cmd("curl -s http://otel-collector:13133/")
        self.assertTrue(ok)
        self.assertIn("Server available", out)

    def test_otlp_receiver_probe_prometheus_text_and_queries(self):
        self.fix_and_apply()
        ok, out = self.run_cmd("curl -s -i -X POST http://otel-collector:4318/v1/traces -H 'Content-Type: application/json' -d '{}'")
        self.assertIn("200 OK", out)
        ok, out = self.run_cmd("curl -s http://otel-collector:4317/")
        self.assertFalse(ok)
        self.assertIn("(52)", out)
        ok, out = self.run_cmd("curl -s http://otel-collector:8889/metrics | head -3")
        self.assertTrue(out.startswith("# HELP"), out)
        ok, out = self.run_cmd("curl -s 'http://prometheus:9090/api/v1/query?query=sum(app_orders_placed_total)'")
        self.assertIn('"status":"success"', out)
        self.assertIn('"54"', out)
        ok, out = self.run_cmd("curl -s 'http://prometheus:9090/api/v1/query?query=rate(x['")
        self.assertIn("error", out)
        ok, out = self.run_cmd("curl -s 'http://tempo:3200/api/search?tags=service.name%3Dpayment&limit=3'")
        self.assertEqual(out.count('"traceID"'), 3)
        tid = re.search(r'"traceID":"([0-9a-f]+)"', out).group(1)
        ok, out = self.run_cmd(f"curl -s http://tempo:3200/api/traces/{tid}")
        self.assertIn('"batches"', out)
        sid2 = "t-w2-otel-logs"
        OE.get_state(sid2, "otel-log-trace-correlation")
        try:
            for n, tx in OFIX["otel-log-trace-correlation"](OE._ensure(sid2)["state"]["files"]).items():
                OE.apply_action(sid2, "edit_file", {"file": n, "content": tx})
                OE.apply_action(sid2, "apply_file", {"file": n})
            OE.apply_action(sid2, "run_command", {"command": 'curl -s -G http://loki:3100/loki/api/v1/query_range --data-urlencode \'query={service_name="payment"} |= "declined"\''})
            self.assertIn("card declined", OE._ensure(sid2)["cmdlog"][-1]["out"])
            OE.apply_action(sid2, "run_command", {"command": 'curl -s http://loki:3100/loki/api/v1/query_range?query=nope'})
            self.assertIn("parse error", OE._ensure(sid2)["cmdlog"][-1]["out"])
        finally:
            OE.drop_session(sid2)
        ok, out = self.run_cmd("curl -s http://tempo:9999/")
        self.assertFalse(ok)
        ok, out = self.run_cmd("curl -s http://nosuch/")
        self.assertIn("(6)", out)

    def test_promql_action_is_read_only_and_reports_parse_errors(self):
        self.fix_and_apply()
        before = copy.deepcopy(OE._ensure(self.sid)["state"]["applied"])
        r = OE.apply_action(self.sid, "promql", {"expr": "count(http_server_duration_milliseconds_count)"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["promql"]["resultType"], "vector")
        self.assertGreaterEqual(len(r["promql"]["result"]), 1)
        bad = OE.apply_action(self.sid, "promql", {"expr": "sum("})
        self.assertFalse(bad["ok"])
        self.assertIn("error", bad["error"].lower())
        self.assertFalse(OE.apply_action(self.sid, "promql", {"expr": ""})["ok"])
        self.assertEqual(before, OE._ensure(self.sid)["state"]["applied"])

    def test_set_env_edits_and_applies_the_deployment(self):
        ok, out = self.run_cmd("kubectl set env deploy/payment OTEL_BSP_SCHEDULE_DELAY=1234")
        self.assertTrue(ok, out)
        st = OE._ensure(self.sid)["state"]
        self.assertIn("1234", st["applied"]["services.yaml"])
        self.assertEqual(st["files"]["services.yaml"], st["applied"]["services.yaml"])
        ok, out = self.run_cmd("kubectl set env deploy/payment OTEL_BSP_SCHEDULE_DELAY-")
        self.assertNotIn("1234", OE._ensure(self.sid)["state"]["applied"]["services.yaml"])
        self.assertFalse(self.run_cmd("kubectl set env deploy/nosuch A=1")[0])
        self.assertFalse(self.run_cmd("kubectl set env deploy/payment")[0])

    def test_shell_in_otel_console_and_contrib_alias(self):
        ok, out = self.run_cmd("for s in frontend checkout; do kubectl logs deploy/$s -n shop; done | wc -l")
        self.assertEqual(out.strip(), "2")
        self.assertTrue(self.run_cmd("otelcol-contrib validate --config=/etc/otelcol/config.yaml")[0])

    def test_trace_rows_carry_span_detail_for_the_waterfall(self):
        self.fix_and_apply()
        tr = OE.get_state(self.sid, "otel-health-check-extension-readiness")["views"]["traces"]["rows"]
        full = [r for r in tr if r["spans"] == 7][0]
        self.assertEqual(len(full["detail"]), 7)
        self.assertEqual(sum(1 for s in full["detail"] if s["parent"] is None), 1)
        pipes = OE.get_state(self.sid, "otel-health-check-extension-readiness")["views"]["collector"]["pipelines"]
        self.assertEqual({p["signal"] for p in pipes}, {"traces", "metrics"})

    def test_otlphttp_path_model_only_applies_when_the_backend_declares_one(self):
        res = S.run(ol.W.make_world(backends=copy.deepcopy(ol.BACKENDS)), OFIX["otel-health-check-extension-readiness"](ofresh("otel-health-check-extension-readiness")["files"])["collector.yaml"],
                    ol.svc_yaml())
        self.assertTrue(res.stores)


class ShellUnitTests(SimpleTestCase):
    def test_stage_commands(self):
        run = lambda line: mesh_shell.run({}, line, lambda e, l: (True, "b\na\nb\nc"))  # noqa: E731
        self.assertEqual(run("x | sort | uniq -c")[1].split("\n")[0].split(), ["1", "a"])
        self.assertEqual(run("x | grep -c b")[1], "2")
        self.assertEqual(run("x | grep -v b")[1], "a\nc")
        self.assertEqual(run("x | head -n 1")[1], "b")
        self.assertEqual(run("x | tail -1")[1], "c")
        self.assertEqual(run("x | sort -u")[1], "a\nb\nc")
        self.assertEqual(run("x | awk '{print $1}' | sort -r | head -1")[1], "c")
        self.assertEqual(run("x | sed 's/b/z/g' | head -1")[1], "z")
        self.assertFalse(run("x | grep")[0])
        self.assertFalse(run("for i in 1 2 3; do x")[0])
        self.assertTrue(run("echo hi && echo there")[1].endswith("there"))
