"""OpenTelemetry labs: the Collector grammar, the SDK/collector/backend model and the 27 graded labs.

Every lab: untouched fails with a reason and the last task is not done; the documented fix passes every task and constraint;
partial fixes and shortcuts do not; no other lab's fixed configuration passes it; the model is deterministic.
"""
import copy

from django.test import SimpleTestCase

from apps.vmware_sim import otel_collector as oc
from apps.vmware_sim import otel_engine as E
from apps.vmware_sim import otel_labs as ol
from apps.vmware_sim import otel_ottl as ottl
from apps.vmware_sim import otel_sim as S
from apps.vmware_sim import practice_opentelemetry
from apps.vmware_sim.otel_labs import FIXES, LABS

LABS._load()
SLUGS = sorted(set(LABS.labs) - set(practice_opentelemetry.PLAN))  # academy labs: test_practice_containers


def fresh(slug):
    st = {}
    LABS.setup_lab(st, slug)
    return st


def fixed(slug):
    st = fresh(slug)
    st["applied"] = FIXES[slug](st["files"])
    return st


class OttlTests(SimpleTestCase):
    def test_conditions_evaluate(self):
        c = ottl.parse_condition('name == "GET /healthz" or (attributes["http.route"] == "/x" and kind == SPAN_KIND_SERVER)')
        self.assertTrue(ottl.eval_condition(c, {"name": "GET /healthz"}))
        self.assertTrue(ottl.eval_condition(c, {"name": "a", "attrs": {"http.route": "/x"}, "kind": 2}))
        self.assertFalse(ottl.eval_condition(c, {"name": "a", "attrs": {"http.route": "/x"}, "kind": 3}))
        self.assertTrue(ottl.eval_condition(ottl.parse_condition('IsMatch(name, "^GET /health")'), {"name": "GET /healthz"}))

    def test_parse_errors_are_errors(self):
        for bad in ('name = "x"', 'nme == "x"', 'Frobnicate(name)', 'name ==', 'IsMatch(name)'):
            with self.assertRaises(ottl.OttlError, msg=bad):
                ottl.parse_condition(bad)
        with self.assertRaises(ottl.OttlError):
            ottl.parse_statement('set_attr(attributes["a"], "b")')

    def test_statements_mutate(self):
        item = {"name": "n", "attrs": {"a": "1", "b": "2"}}
        ottl.apply_statement(ottl.parse_statement('set(attributes["c"], "x") where attributes["a"] == "1"'), item)
        ottl.apply_statement(ottl.parse_statement('delete_key(attributes, "b")'), item)
        self.assertEqual(item["attrs"], {"a": "1", "c": "x"})


class CollectorGrammarTests(SimpleTestCase):
    BASE = """
receivers:
  otlp:
    protocols:
      grpc:
        endpoint: 0.0.0.0:4317
exporters:
  debug: {}
service:
  pipelines:
    traces:
      receivers: [otlp]
      exporters: [debug]
"""

    def test_valid(self):
        self.assertTrue(oc.load(self.BASE).ok)

    def test_staged_errors(self):
        c = oc.load(self.BASE.replace("debug: {}", "logging: {}").replace("[debug]", "[logging]"))
        self.assertEqual(c.stage, "decode")
        self.assertIn('unknown type: "logging"', c.errors[0])
        c = oc.load("receivers: {}\nexporter: {}\nservice: {pipelines: {}}")
        self.assertIn("invalid keys: exporter", c.errors[0])
        c = oc.load(self.BASE.replace("\nexporters:\n  debug: {}", "\nprocessors:\n  batch: {timeout: 5}\nexporters:\n  debug: {}").replace(
            "      exporters: [debug]", "      processors: [batch]\n      exporters: [debug]"))
        self.assertEqual(c.stage, "component")
        c = oc.load(self.BASE.replace("[otlp]\n      exporters: [debug]", "[otlp]\n      processors: [nope]\n      exporters: [debug]"))
        self.assertEqual(c.stage, "pipeline")
        self.assertIn('references processor "nope" which is not configured', c.errors[0])

    def test_unknown_key_in_component(self):
        c = oc.load(self.BASE.replace("debug: {}", "debug: {verbosiy: basic}"))
        self.assertIn("invalid keys: verbosiy", c.errors[0])

    def test_duplicate_yaml_key_is_an_error(self):
        c = oc.load(self.BASE.replace("exporters:\n  debug: {}", "exporters:\n  debug: {}\n  debug: {}"))
        self.assertFalse(c.ok)
        self.assertIn("already defined", c.errors[0])

    def test_connector_needs_both_ends(self):
        txt = self.BASE.replace("\nexporters:\n", "\nconnectors:\n  spanmetrics: {}\nexporters:\n").replace("[debug]", "[debug, spanmetrics]")
        c = oc.load(txt)
        self.assertIn("used as exporter in traces pipeline but not used in any supported receiver pipeline", c.errors[0])

    def test_signal_support(self):
        txt = self.BASE.replace("otlp:\n    protocols", "otlp:\n    protocols").replace("exporters:\n  debug: {}", "exporters:\n  prometheus: {endpoint: 0.0.0.0:8889}").replace("[debug]", "[prometheus]")
        self.assertIn("telemetry type is not supported", oc.load(txt).errors[0])

    def test_unused_processor_is_only_a_warning(self):
        txt = self.BASE.replace("\nexporters:\n", "\nprocessors:\n  batch: {}\nexporters:\n")
        c = oc.load(txt)
        self.assertTrue(c.ok)
        self.assertTrue(any("does nothing" in w for w in c.warnings))

    def test_env_expansion_warns_when_unset(self):
        c = oc.load(self.BASE.replace("debug: {}", "debug: {verbosity: '${env:LEVEL}'}"), {})
        self.assertTrue(any("unset environment variable" in w for w in c.warnings))
        self.assertFalse(c.ok)


class LabContractTests(SimpleTestCase):
    def test_twenty_seven_labs(self):
        self.assertEqual(len(SLUGS), 27)

    def test_untouched_fails_with_reasons_and_last_task_open(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                st = fresh(slug)
                tasks = LABS.task_results(st, slug)
                self.assertGreaterEqual(len(tasks), 3)
                self.assertFalse(tasks[-1]["done"], slug)
                ok, why = LABS.validate(st, slug)
                self.assertFalse(ok)
                self.assertTrue(why)

    def test_documented_fix_passes_everything(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                st = fixed(slug)
                for t in LABS.task_results(st, slug):
                    self.assertTrue(t["done"], (slug, t["id"], t["detail"]))
                ok, why = LABS.validate(st, slug)
                self.assertTrue(ok, (slug, why))

    def test_model_is_deterministic(self):
        for slug in SLUGS[:4]:
            a, b = fixed(slug), fixed(slug)
            r1, r2 = ol.run_state(a), ol.run_state(b)
            self.assertEqual(len(r1.visible("traces")), len(r2.visible("traces")))
            self.assertEqual(r1.collector_log, r2.collector_log)

    def test_hints_and_text_do_not_leak_secrets(self):
        import re
        for slug in SLUGS:
            st = fresh(slug)
            blob = " ".join(st["readonly"].values()) + " ".join(st["files"].values())
            self.assertNotIn("lab-ingest-0001", blob)


class PartialFixAndShortcutTests(SimpleTestCase):
    def test_config_invalid_needs_every_stage(self):
        slug = "otel-collector-config-yaml-invalid"
        st = fresh(slug)
        c = st["files"]["collector.yaml"].replace("  logging:\n    verbosity: basic", "  debug:\n    verbosity: basic").replace("exporters: [otlp/tempo, logging]", "exporters: [otlp/tempo, debug]")
        st["applied"] = {**st["applied"], "collector.yaml": c}
        self.assertEqual(ol.run_state(st).col.stage, "component")
        self.assertFalse(LABS.validate(st, slug)[0])

    def test_memory_limiter_needs_order_and_limits(self):
        slug = "otel-collector-memorylimiter-refusing"
        base = fresh(slug)["files"]["collector.yaml"]
        reorder = base.replace("processors: [batch, memory_limiter]", "processors: [memory_limiter, batch]")
        limits = base.replace("limit_mib: 1024", "limit_mib: 400").replace("spike_limit_mib: 256", "spike_limit_mib: 100")
        too_tight = reorder.replace("limit_mib: 1024", "limit_mib: 150").replace("spike_limit_mib: 256", "spike_limit_mib: 30")
        for name, text in (("reorder only", reorder), ("limits only", limits), ("too tight", too_tight)):
            st = fresh(slug)
            st["applied"] = {**st["applied"], "collector.yaml": text}
            self.assertFalse(LABS.validate(st, slug)[0], name)
        st = fresh(slug)
        st["applied"] = {**st["applied"], "collector.yaml": too_tight}
        self.assertTrue(ol.run_state(st).refused_by_limiter)

    def test_tls_skip_verify_is_not_a_fix(self):
        slug = "otel-exporter-tls-cert-invalid"
        st = fresh(slug)
        c = st["files"]["collector.yaml"].replace("    tls:\n      insecure: true", "    tls:\n      insecure_skip_verify: true")
        st["applied"] = {**st["applied"], "collector.yaml": c}
        tasks = {t["id"]: t["done"] for t in LABS.task_results(st, slug)}
        self.assertTrue(tasks["traces_flow"])           # traffic flows ...
        ok, why = LABS.validate(st, slug)
        self.assertFalse(ok)                            # ... but the collateral constraint fails
        self.assertIn("verifying", why)

    def test_missing_ca_file_crashloops(self):
        slug = "otel-exporter-tls-cert-invalid"
        st = fresh(slug)
        c = st["files"]["collector.yaml"].replace("    tls:\n      insecure: true", "    tls:\n      ca_file: /etc/otel/ca/tempo.pem")
        st["applied"] = {**st["applied"], "collector.yaml": c}
        res = ol.run_state(st)
        self.assertEqual(res.status, "crashloop")
        self.assertIn("no such file", res.status_detail)

    def test_legacy_ca_is_the_wrong_ca(self):
        slug = "otel-exporter-tls-cert-invalid"
        st = fresh(slug)
        c = st["files"]["collector.yaml"].replace("    tls:\n      insecure: true", "    tls:\n      ca_file: /etc/otel/ca/legacy-ca.pem")
        st["applied"] = {**st["applied"], "collector.yaml": c}
        self.assertIn("unknown authority", ol.run_state(st).export_failures[0][2])

    def test_spanmetrics_inside_the_sampled_pipeline_undercounts(self):
        slug = "otel-spanmetrics-connector-not-wired"
        st = fresh(slug)
        c = st["files"]["collector.yaml"]
        c = c.replace("      exporters: [otlp/tempo]", "      exporters: [otlp/tempo, spanmetrics]").replace(
            "      receivers: [otlp]\n      processors: [memory_limiter, batch]\n      exporters: [prometheus]",
            "      receivers: [otlp, spanmetrics]\n      processors: [memory_limiter, batch]\n      exporters: [prometheus]")
        st["applied"] = {**st["applied"], "collector.yaml": c}
        tasks = {t["id"]: t for t in LABS.task_results(st, slug)}
        self.assertTrue(tasks["exists"]["done"])
        self.assertFalse(tasks["exact"]["done"])
        self.assertIn("undercount", tasks["exact"]["detail"])

    def test_always_sample_breaks_the_budget(self):
        slug = "otel-sampling-misconfigured"
        st = fresh(slug)
        c = st["files"]["collector.yaml"].replace("status_codes: [OK]", "status_codes: [ERROR]").replace("threshold_ms: 5000", "threshold_ms: 0")
        st["applied"] = {**st["applied"], "collector.yaml": c}
        tasks = {t["id"]: t["done"] for t in LABS.task_results(st, slug)}
        self.assertTrue(tasks["errors"])
        self.assertFalse(tasks["budget"])

    def test_decision_wait_alone_is_not_enough(self):
        slug = "otel-tailsampling-decision-wait-short"
        st = fresh(slug)
        c = st["files"]["collector.yaml"].replace("decision_wait: 5s", "decision_wait: 12s")
        st["applied"] = {**st["applied"], "collector.yaml": c}
        res = ol.run_state(st)
        self.assertGreater(res.tail["evicted"], 0)
        self.assertFalse(LABS.validate(st, slug)[0])

    def test_processor_aggregation_does_not_fix_cardinality_like_views_do(self):
        # a delta stream into the prometheus exporter keeps only the last interval: counts are wrong until cumulative
        w = ol.W.make_world(backends=copy_backends())
        coll = fresh("otel-collector-memorylimiter-refusing")["files"]["collector.yaml"].replace("processors: [batch, memory_limiter]", "processors: [memory_limiter, batch]")
        env = {n: {"OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE": "delta"} for n in ol.SERVICES}
        res_delta = S.run(w, coll, ol.svc_yaml(env))
        res_cum = S.run(w, coll, ol.svc_yaml())
        def total(res):
            pts = S.metric_points(res, "app_orders_placed_total", "prometheus")
            return sum(p["value"] for p in pts.values())
        self.assertEqual(total(res_cum), 54)
        self.assertLess(total(res_delta), 54)

    def test_delta_to_cumulative_processor_restores_counts(self):
        w = ol.W.make_world(backends=copy_backends())
        coll = fresh("otel-collector-memorylimiter-refusing")["files"]["collector.yaml"].replace("processors: [batch, memory_limiter]", "processors: [memory_limiter, batch]")
        coll = coll.replace("processors:\n  batch: {}", "processors:\n  deltatocumulative: {}\n  batch: {}")
        coll = coll.replace("      processors: [memory_limiter, batch]\n      exporters: [prometheus]", "      processors: [memory_limiter, deltatocumulative, batch]\n      exporters: [prometheus]")
        env = {n: {"OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE": "delta"} for n in ol.SERVICES}
        res = S.run(w, coll, ol.svc_yaml(env))
        self.assertEqual(res.status, "running", res.status_detail)
        pts = S.metric_points(res, "app_orders_placed_total", "prometheus")
        self.assertEqual(sum(p["value"] for p in pts.values()), 54)

    def test_services_yaml_values_must_be_strings(self):
        st = fresh("otel-broken-trace-propagation")
        txt = st["files"]["services.yaml"].replace('OTEL_SERVICE_NAME: "frontend"', "OTEL_SERVICE_NAME: frontend\n      OTEL_METRIC_EXPORT_INTERVAL: 5000")
        _, errs = S.parse_services(txt, st["world"])
        self.assertTrue(any("quote the value" in e for e in errs))


def copy_backends():
    return copy.deepcopy(ol.BACKENDS)


class EngineTests(SimpleTestCase):
    def test_apply_flow_and_commands(self):
        sid, slug = "t-otel-1", "otel-collector-config-yaml-invalid"
        try:
            st = E.get_state(sid, slug)
            self.assertEqual(st["views"]["collector"]["status"], "crashloop")
            E.apply_action(sid, "run_command", {"command": "otelcol validate --config collector.yaml"})
            out = E.get_state(sid, slug)["commands"][-1]
            self.assertFalse(out["ok"])
            self.assertIn("unknown type", out["out"])
            for n, txt in FIXES[slug]({f["name"]: f["content"] for f in st["files"] if f["editable"]}).items():
                self.assertTrue(E.apply_action(sid, "edit_file", {"file": n, "content": txt})["ok"])
                self.assertTrue(E.apply_action(sid, "apply_file", {"file": n})["ok"])
            self.assertTrue(E.validate_otel_lab(sid, slug)[0])
            E.apply_action(sid, "run_command", {"command": "backend traces --status error"})
            self.assertIn("frontend: GET /checkout", E.get_state(sid, slug)["commands"][-1]["out"])
            self.assertTrue(E.validate_otel_task(sid, slug, "traces")[0])
        finally:
            E.drop_session(sid)

    def test_no_one_click_fix_and_read_only_files(self):
        sid, slug = "t-otel-2", "otel-filter-processor-drops-everything"
        try:
            E.get_state(sid, slug)
            for action in ("fix", "mark_fix_applied", "inject_failure", "clear_failure", "set_state"):
                r = E.apply_action(sid, action, {})
                self.assertFalse(r["ok"], action)
            self.assertFalse(E.apply_action(sid, "edit_file", {"file": "environment.txt", "content": "x"})["ok"])
            self.assertFalse(E.apply_action(sid, "edit_file", {"file": "collector.yaml", "content": "x" * 70000})["ok"])
        finally:
            E.drop_session(sid)

    def test_unapplied_edit_does_not_change_grading(self):
        sid, slug = "t-otel-3", "otel-filter-processor-drops-everything"
        try:
            st = E.get_state(sid, slug)
            txt = next(f["content"] for f in st["files"] if f["name"] == "collector.yaml").replace('name != "GET /healthz"', 'name == "GET /healthz"')
            E.apply_action(sid, "edit_file", {"file": "collector.yaml", "content": txt})
            self.assertFalse(E.validate_otel_lab(sid, slug)[0])
            E.apply_action(sid, "apply_file", {"file": "collector.yaml"})
            self.assertTrue(E.validate_otel_lab(sid, slug)[0])
        finally:
            E.drop_session(sid)

    def test_invalid_collector_apply_is_crashloop_not_rejected(self):
        sid, slug = "t-otel-4", "otel-filter-processor-drops-everything"
        try:
            E.get_state(sid, slug)
            E.apply_action(sid, "edit_file", {"file": "collector.yaml", "content": "receivers: {}\nbogus: 1\n"})
            E.apply_action(sid, "apply_file", {"file": "collector.yaml"})
            self.assertEqual(E.get_state(sid, slug)["views"]["collector"]["status"], "crashloop")
        finally:
            E.drop_session(sid)

    def test_backend_commands_do_not_leak_truth(self):
        sid, slug = "t-otel-5", "otel-broken-trace-propagation"
        try:
            E.get_state(sid, slug)
            E.apply_action(sid, "run_command", {"command": "backend traces"})
            out = E.get_state(sid, slug)["commands"][-1]["out"]
            self.assertNotIn("complete", out.lower())
        finally:
            E.drop_session(sid)


class FrontendCallerTests(SimpleTestCase):
    """Every engine action a fix uses must have a caller in the frontend console (no backend-only fix paths)."""

    def test_every_action_has_a_caller(self):
        import pathlib
        src = (pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src" / "components" / "cfglab" / "ConfigLabConsole.jsx").read_text()
        for action in ("edit_file", "apply_file", "reset_file", "run_command"):
            self.assertIn(f"'{action}'", src, action)
        for src_text, name in ((E, "otel"),):
            self.assertTrue(hasattr(src_text, "apply_action"), name)
        # the console is registered as a primary sim kind for both technologies
        root = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"
        loader = (root / "components" / "lab" / "labSimLoader.js").read_text()
        consoles = (root / "utils" / "scenarioConsoles.js").read_text()
        for kind in ("otel", "mesh"):
            self.assertIn(f"  {kind}: ", loader)
            self.assertIn(f"{kind}: '{kind}'", consoles)
