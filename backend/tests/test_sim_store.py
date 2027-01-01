"""The durable environment store, the shared resource index and its events, and lab cleanup."""

import threading
import uuid

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from apps.itsm import company
from apps.labs.models import LabSession, SimDocument
from apps.labs.provisioner import get_provisioner
from apps.labs.provisioner.simulation import server_identity as si
from apps.labs.provisioner.simulation import sim_store
from apps.question_bank.models import Scenario, Technology
from apps.vmware_sim import docker_engine as de
from apps.vmware_sim import engine as vmw
from apps.vmware_sim import k8s_engine as ke

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "sim-store-tests"}}
UPGRADED = {"default": {**LOCMEM["default"], "KEY_PREFIX": "99.0.0"}}
GRADED_SLUG = "k8s-statefulset-storageclass-headless"


def _node(state, name):
    return next(n for n in state["cluster"]["nodes"] if n["name"] == name)


def _container(state, name):
    return next(c for c in state["daemon"]["containers"] if c["shortName"] == name)


@override_settings(CACHES=LOCMEM)
class SimStoreTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.tech = Technology.objects.create(name="Sim store", icon="terminal")
        self.scenario = Scenario.objects.create(
            title="Sim store lab", slug="sim-store-lab", technology=self.tech, description="x", is_active=True,
        )
        self.user = self._user("simone")

    def _user(self, name):
        return get_user_model().objects.create_user(username=name, email=f"{name}@example.com", password="pass12345")

    def _session(self, user=None, **extra):
        return LabSession.objects.create(
            user=user or self.user, scenario=self.scenario, status="RUNNING", provider="simulation", **extra,
        )


class DurabilityTests(SimStoreTestCase):
    def test_state_survives_a_cleared_cache(self):
        sid = str(self._session().id)
        ke.get_state(sid)
        self.assertTrue(ke.apply_action(sid, "cordon_node", {"node_name": "node2"})["ok"])
        name = de.get_state(sid)["daemon"]["containers"][0]["shortName"]
        de.apply_action(sid, "stop_container", {"container": name})
        vmw.get_state(sid)
        self.assertTrue(vmw.apply_action(sid, "power_off", {"vm_name": "api-prod-01"})["ok"])
        stopped = _container(de.get_state(sid), name)["state"]

        cache.clear()

        self.assertTrue(_node(ke.get_state(sid), "node2")["unschedulable"])
        self.assertEqual(_container(de.get_state(sid), name)["state"], stopped)
        vms = vmw.get_state(sid)["inventory"]["vms"]
        self.assertEqual(next(v for v in vms if v["name"] == "api-prod-01")["power"], "poweredOff")

    def test_state_survives_an_app_upgrade_that_changes_the_cache_prefix(self):
        sid = str(self._session().id)
        ke.get_state(sid)
        ke.apply_action(sid, "cordon_node", {"node_name": "node2"})
        with override_settings(CACHES=UPGRADED):
            self.assertTrue(_node(ke.get_state(sid), "node2")["unschedulable"])

    def test_two_users_are_isolated(self):
        other = self._user("sam")
        mine, theirs = str(self._session().id), str(self._session(other).id)
        ke.get_state(mine)
        ke.get_state(theirs)
        ke.apply_action(mine, "cordon_node", {"node_name": "node2"})
        cache.clear()
        self.assertFalse(_node(ke.get_state(theirs), "node2").get("unschedulable"))
        self.assertEqual(SimDocument.objects.get(env_id=mine, engine="kubernetes").user, self.user)
        self.assertEqual(SimDocument.objects.get(env_id=theirs, engine="kubernetes").user, other)

    def test_an_id_without_a_lab_session_stays_in_the_cache(self):
        ke.get_state(str(uuid.uuid4()))
        ke.get_state("preview")
        self.assertFalse(SimDocument.objects.exists())

    def test_a_named_owner_makes_an_environment_durable(self):
        env = str(uuid.uuid4())
        sim_store.save(env, "docker", {"state": {}}, user=self.user)
        sim_store.save(env, "docker", {"state": {"containers": []}})
        cache.clear()
        self.assertEqual(sim_store.load(env, "docker"), {"state": {"containers": []}})

    def test_drop_environment_removes_everything(self):
        sid = str(self._session().id)
        ke.get_state(sid)
        de.get_state(sid)
        vmw.get_state(sid)
        si.upsert_server(sid, {"hostname": "srv1"}, source="test")
        sim_store.drop_environment(sid)
        self.assertFalse(SimDocument.objects.filter(env_id=sid).exists())
        self.assertEqual(sim_store.resources(sid), [])
        self.assertEqual(si.list_servers(sid), [])
        self.assertEqual(si.consume_events(sid), [])

    def test_stopping_a_lab_drops_its_state(self):
        session = self._session()
        ke.get_state(str(session.id))
        get_provisioner("simulation").terminate_lab(session)
        self.assertFalse(SimDocument.objects.filter(env_id=session.id).exists())
        self.assertIsNone(ke._load_session(str(session.id)))

    def test_an_ended_session_keeps_no_rows_and_gets_no_new_ones(self):
        session = self._session()
        ke.get_state(str(session.id))
        session.mark_terminated()
        self.assertFalse(SimDocument.objects.filter(env_id=session.id).exists())
        ke.apply_action(str(session.id), "cordon_node", {"node_name": "node2"})
        self.assertFalse(SimDocument.objects.filter(env_id=session.id).exists())

    def test_an_older_document_is_upgraded_and_a_newer_one_is_left_alone(self):
        sim_store.register("probe", prefix="probe", schema_version=2, upgrade=lambda d, v: {**d, "from": v})
        self.addCleanup(sim_store._engines.pop, "probe")
        old, new = uuid.uuid4(), uuid.uuid4()
        SimDocument.objects.create(user=self.user, env_id=old, engine="probe", schema_version=1, data='{"a": 1}')
        SimDocument.objects.create(user=self.user, env_id=new, engine="probe", schema_version=3, data='{"a": 3}')
        self.assertEqual(sim_store.load(old, "probe"), {"a": 1, "from": 1})
        self.assertIsNone(sim_store.load(new, "probe"))
        sim_store.save(new, "probe", {"a": 0})
        self.assertEqual(SimDocument.objects.get(env_id=new, engine="probe").data, '{"a": 3}')


class ResourceIndexTests(SimStoreTestCase):
    def test_vm_off_and_node_not_ready_show_in_the_company_snapshot(self):
        sid = str(self._session().id)
        ke.get_state(sid)
        self.assertEqual(ke.run_command(sid, "ssh node3 systemctl stop kubelet")["exit_code"], 0)
        vmw.get_state(sid)
        vmw.apply_action(sid, "power_off", {"vm_name": "api-prod-01"})
        cache.clear()  # the overlay reads the durable state too
        status = {i["name"]: i["status"] for i in company.snapshot(self.user)["items"]}
        self.assertEqual(status["api-prod-01"], "down")
        self.assertEqual(status["node3"], "down")
        self.assertEqual(status["node2"], "up")

    def test_index_spans_the_three_engines_with_dependencies(self):
        sid = str(self._session().id)
        ke.get_state(sid)
        de.get_state(sid)
        vmw.get_state(sid)
        rows = sim_store.resources(sid)
        ids = {r["id"] for r in rows}
        self.assertEqual({r["engine"] for r in rows}, {"kubernetes", "docker", "vmware"})
        self.assertEqual(len(ids), len(rows))
        self.assertTrue(all(dep in ids for r in rows for dep in r["depends_on"]))

    def test_status_changes_are_published_with_a_trace_id_and_kept(self):
        sid = str(self._session().id)
        vmw.get_state(sid)
        vmw.apply_action(sid, "power_off", {"vm_name": "api-prod-01"})
        cache.clear()
        event = next(
            e for e in si.consume_events(sid)
            if e["type"] == "resource.status" and e["payload"]["name"] == "api-prod-01"
        )
        self.assertEqual((event["payload"]["previous"], event["payload"]["status"]), ("up", "down"))
        self.assertIn(event, si.events_for_trace(sid, event["trace_id"]))

    def test_polling_an_unchanged_cluster_adds_no_events(self):
        sid = str(self._session().id)
        ke.get_state(sid)
        before = len(si.consume_events(sid))
        ke.get_state(sid)
        self.assertEqual(len(si.consume_events(sid)), before)


class GradedClusterTests(SimStoreTestCase):
    def test_nodes_are_mirrored_beside_the_primary_without_company_hosts(self):
        sid = str(self._session().id)
        si.upsert_server(sid, {"hostname": "k8s-master", "tags": {"role": "primary"}}, source="test")
        before = ke.run_command(sid, "ssh worker-1 systemctl is-active kubelet", GRADED_SLUG)
        ke.get_state(sid, GRADED_SLUG)
        names = {s["hostname"] for s in si.list_servers(sid)}
        self.assertIn("worker-1", names)
        self.assertEqual(names & {ci["name"] for ci in company.CATALOGUE}, set())
        self.assertEqual(si.get_primary(sid)["hostname"], "k8s-master")
        self.assertEqual(ke.run_command(sid, "ssh worker-1 systemctl is-active kubelet", GRADED_SLUG), before)
        self.assertEqual(before["exit_code"], 0, before)

    def test_a_not_ready_node_stays_powered_and_is_never_the_only_server(self):
        sid = str(self._session().id)
        nodes = [{"name": "worker-1", "status": "NotReady", "roles": ["worker"], "capacity": {"cpu": "4", "memory": "8Gi"}}]
        ke._mirror_nodes(sid, nodes)
        self.assertEqual(si.list_servers(sid), [])
        si.upsert_server(sid, {"hostname": "k8s-master", "tags": {"role": "primary"}}, source="test")
        ke._mirror_nodes(sid, nodes)
        node = next(s for s in si.list_servers(sid) if s["hostname"] == "worker-1")
        self.assertEqual((node["power"], node["mem_mb"]), ("on", 8192))


@override_settings(CACHES=LOCMEM)
class LockTests(SimpleTestCase):
    def test_one_environment_has_one_writer_and_the_lock_is_reentrant(self):
        order, entered = [], threading.Event()

        def second():
            entered.set()
            with sim_store.lock("env"):
                order.append("second")

        with sim_store.lock("env"):
            with sim_store.lock("env"):
                worker = threading.Thread(target=second)
                worker.start()
                entered.wait(2)
                worker.join(0.2)
                order.append("first")
        worker.join(5)
        self.assertEqual(order, ["first", "second"])
        if not getattr(settings, "DESKTOP_MODE", False):
            self.assertIsNone(cache.get("sim_lock:env"))
