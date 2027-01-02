"""Container-group academy labs: every task is false untouched, every lab passes after the reference fix of its faults,
and no two labs of a technology plant the same set of faults."""

import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import docker_engine as de
from apps.vmware_sim import k8s_engine as ke
from apps.vmware_sim import mesh_engine as me
from apps.vmware_sim import otel_engine as oe
from tests import monitoring_lab_helpers as mh
from apps.vmware_sim import practice_grafana, practice_opentelemetry, practice_prometheus
from apps.vmware_sim import practice_docker, practice_kubernetes, practice_service_mesh

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "practice-containers"}}


def reference(mod, slug):
    return [step for f in mod.chosen(slug) for step in f.fix]


DOCKER_FIX = {slug: reference(practice_docker, slug) for slug in practice_docker.PLAN}

K8S_FIX = {slug: reference(practice_kubernetes, slug) for slug in practice_kubernetes.PLAN}


class _K8s(SimpleTestCase):
    def run_cmds(self, sid, cmds):
        for line in cmds:
            res = ke.run_command(sid, line)
            self.assertEqual(res["exit_code"], 0, f"{line!r}: {res['output']}")

MESH_FIX = {slug: reference(practice_service_mesh, slug) for slug in practice_service_mesh.PLAN}


class _Mesh(SimpleTestCase):
    def run_fix(self, sid, steps):
        for step in steps:
            if isinstance(step, str):
                res = me.apply_action(sid, "run_command", {"command": step})
            else:
                res = me.apply_action(sid, "edit_file", {"file": step[1], "content": step[2]})
            self.assertTrue(res["ok"] and res.get("command_ok", True), (step, res))

OTEL_FIX = {slug: practice_opentelemetry.reference_steps(slug) for slug in practice_opentelemetry.PLAN}


class _Otel(SimpleTestCase):
    def run_fix(self, sid, steps):
        for step in steps:
            if step[0] == "edit":
                res = oe.apply_action(sid, "edit_file", {"file": step[1], "content": step[2]})
            else:
                res = oe.apply_action(sid, "apply_file", {"file": step[1]})
            self.assertTrue(res["ok"], (step[:2], res))


class _Docker(SimpleTestCase):
    def start(self, slug):
        sid = str(uuid.uuid4())
        de.get_state(sid, slug)
        return sid

    def do(self, sid, steps):
        for step in steps:
            if isinstance(step, str):
                res = de.apply_action(sid, "cli", {"line": step})
            else:
                res = de.apply_action(sid, "write_file", {"path": step[1], "content": step[2]})
            self.assertTrue(res["ok"], (step, res))


@override_settings(CACHES=LOCMEM)
class DockerPracticeTests(_Docker):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_fault_sets_are_unique(self):
        sets = [frozenset(v) for v in practice_docker.PLAN.values()]
        self.assertEqual(len(sets), len(set(sets)))

    def test_every_lab_fails_untouched_and_passes_after_its_fix(self):
        bad = []
        for slug in practice_docker.PLAN:
            sid = self.start(slug)
            early = [t["id"] for t in de.lab_task_results(sid, slug) if t["done"]]
            if early:
                bad.append((slug, "already done", early))
            try:
                self.do(sid, DOCKER_FIX[slug])
            except AssertionError as exc:
                bad.append((slug, "step failed", str(exc)[:200]))
                continue
            ok, why = de.validate_docker_lab(sid, slug)
            if not ok:
                bad.append((slug, why))
            cache.clear()
        self.assertEqual(bad[:12], [], f"{len(bad)} bad labs")


@override_settings(CACHES=LOCMEM)
class KubernetesPracticeTests(_K8s):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_fault_sets_are_unique(self):
        sets = [frozenset(v) for v in practice_kubernetes.PLAN.values()]
        self.assertEqual(len(sets), len(set(sets)))

    def test_every_lab_fails_untouched_and_passes_after_its_fix(self):
        bad = []
        for slug in practice_kubernetes.PLAN:
            sid = str(uuid.uuid4())
            ke.get_state(sid, slug)
            early = [t["id"] for t in ke.lab_task_results(sid, slug) if t["done"]]
            if early:
                bad.append((slug, "already done", early))
            try:
                self.run_cmds(sid, K8S_FIX[slug])
            except AssertionError as exc:
                bad.append((slug, "step failed", str(exc)[:300]))
                continue
            ok, why = ke.validate_k8s_lab(sid, slug)
            if not ok:
                bad.append((slug, why))
            cache.clear()
        self.assertEqual(bad[:12], [], f"{len(bad)} bad labs")


@override_settings(CACHES=LOCMEM)
class MeshPracticeTests(_Mesh):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_fault_sets_are_unique(self):
        sets = [frozenset(v) for v in practice_service_mesh.PLAN.values()]
        self.assertEqual(len(sets), len(set(sets)))

    def test_every_lab_fails_untouched_and_passes_after_its_fix(self):
        bad = []
        for slug in practice_service_mesh.PLAN:
            sid = str(uuid.uuid4())
            me.get_state(sid, slug)
            early = [t["id"] for t in me.lab_task_results(sid, slug) if t["done"]]
            if early:
                bad.append((slug, "already done", early))
            try:
                self.run_fix(sid, MESH_FIX[slug])
            except AssertionError as exc:
                bad.append((slug, "step failed", str(exc)[:300]))
                continue
            ok, why = me.validate_mesh_lab(sid, slug)
            if not ok:
                bad.append((slug, why))
            me.drop_session(sid)
        self.assertEqual(bad[:12], [], f"{len(bad)} bad labs")


@override_settings(CACHES=LOCMEM)
class OpenTelemetryPracticeTests(_Otel):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_fault_sets_are_unique(self):
        sets = [frozenset(v) for v in practice_opentelemetry.PLAN.values()]
        self.assertEqual(len(sets), len(set(sets)))

    def test_every_lab_fails_untouched_and_passes_after_its_fix(self):
        bad = []
        for slug in practice_opentelemetry.PLAN:
            sid = str(uuid.uuid4())
            oe.get_state(sid, slug)
            early = [t["id"] for t in oe.lab_task_results(sid, slug) if t["done"]]
            if early:
                bad.append((slug, "already done", early))
            try:
                self.run_fix(sid, OTEL_FIX[slug])
            except AssertionError as exc:
                bad.append((slug, "step failed", str(exc)[:300]))
                continue
            ok, why = oe.validate_otel_lab(sid, slug)
            if not ok:
                bad.append((slug, practice_opentelemetry.PLAN[slug], why[:200]))
            cache.clear()
        self.assertEqual(bad[:14], [], f"{len(bad)} bad labs")


PROM_FIX = {slug: practice_prometheus.reference_steps(slug) for slug in practice_prometheus.PLAN}

GRAF_FIX = {slug: practice_grafana.reference_steps(slug) for slug in practice_grafana.PLAN}


def monitoring_fix(lab, steps):
    for step in steps:
        if step[0] == "write":
            lab.write(step[1], step[2])
        elif step[0] == "save":
            lab.save(step[1], step[2])
        elif step[0] == "provision":
            res = lab.act("mon_graf_reload_provisioning")
            assert res.get("applied"), res
        elif step[0] == "reload":
            res = lab.reload()
            assert res.get("applied"), res
        else:
            res = lab.reload_am()
            assert res.get("applied"), res


class _MonitoringPractice:
    mod = None
    fixes: dict = {}

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_fault_sets_are_unique(self):
        sets = [frozenset(v) for v in self.mod.PLAN.values()]
        self.assertEqual(len(sets), len(set(sets)))

    def test_every_lab_fails_untouched_and_passes_after_its_fix(self):
        bad = []
        for slug in self.mod.PLAN:
            lab = mh.Lab(slug)
            early = [k for k, done in lab.tasks().items() if done]
            if early:
                bad.append((slug, "already done", early))
            try:
                monitoring_fix(lab, self.fixes[slug])
            except AssertionError as exc:
                bad.append((slug, "step failed", str(exc)[:300]))
                continue
            ok, why = lab.verdict()
            if not ok:
                bad.append((slug, self.mod.PLAN[slug], why[:200]))
            cache.clear()
        self.assertEqual(bad[:14], [], f"{len(bad)} bad labs")


@override_settings(CACHES=mh.LOCMEM_CACHE)
class PrometheusPracticeTests(_MonitoringPractice, SimpleTestCase):
    mod = practice_prometheus
    fixes = PROM_FIX


@override_settings(CACHES=mh.LOCMEM_CACHE)
class GrafanaPracticeTests(_MonitoringPractice, SimpleTestCase):
    mod = practice_grafana
    fixes = GRAF_FIX
