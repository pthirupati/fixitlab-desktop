"""The dependency graph, machine identity, and the company figures read from simulator state."""

import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.itsm import company
from apps.labs.provisioner.simulation import datacenter_bridge, sim_adapters, sim_graph, sim_store
from apps.labs.provisioner.simulation import server_identity as si
from apps.vmware_sim import aws_engine, datacenter_engine, monitoring_engine

from .test_sim_store import LOCMEM, SimStoreTestCase


def _row(ident, status="up", depends_on=(), **extra):
    return {"id": ident, "name": ident, "status": status, "depends_on": list(depends_on), **extra}


class GraphTests(SimpleTestCase):
    def test_a_failure_reaches_everything_above_it_and_names_the_cause(self):
        out = sim_graph.propagate([
            _row("array", "down"), _row("datastore", depends_on=["array"]), _row("vm", depends_on=["datastore"]),
            _row("shop", depends_on=["vm"]), _row("other"),
        ])
        self.assertEqual(out["shop"], {"status": "degraded", "impacted_by": ["array"]})
        self.assertEqual(out["array"], {"status": "down", "impacted_by": []})
        self.assertEqual(out["other"], {"status": "up", "impacted_by": []})

    def test_a_cycle_ends(self):
        out = sim_graph.propagate([_row("a", depends_on=["b"]), _row("b", "down", depends_on=["a"])])
        self.assertEqual(out["a"]["status"], "degraded")

    def test_one_machine_seen_by_two_engines_has_one_identity(self):
        rows = [
            {"id": "vmware:vm:web01", "kind": "vm", "name": "web01", "engine": "vmware", "status": "up",
             "attrs": {"ip": "10.0.0.11"}},
            {"id": "datacenter:server:web01", "kind": "server", "name": "WEB01.fixitlab.local",
             "engine": "datacenter", "status": "degraded", "attrs": {"serial": "SN1"}},
        ]
        machine = sim_graph.find(rows, "10.0.0.11")
        self.assertEqual(machine["engines"], ["vmware", "datacenter"])
        self.assertEqual((machine["serial"], machine["status"]), ("SN1", "degraded"))

    def test_kubernetes_quantities(self):
        self.assertEqual(sim_adapters.percent("2000m", "4"), 50)
        self.assertEqual(sim_adapters.percent("2048Mi", "8Gi"), 25)
        self.assertIsNone(sim_adapters.percent("", "8Gi"))


@override_settings(CACHES=LOCMEM)
class EngineStoreTests(SimStoreTestCase):
    def test_cloud_and_datacenter_state_is_durable_and_indexed(self):
        sid = str(self._session().id)
        aws_engine.get_state(sid)
        datacenter_engine.get_state(sid)
        cache.clear()
        rows = sim_store.resources(sid)
        self.assertEqual({r["engine"] for r in rows}, {"aws", "datacenter"})
        ids = {r["id"] for r in rows}
        self.assertEqual(len(ids), len(rows))
        self.assertTrue(all(dep in ids for r in rows for dep in r["depends_on"]))

    def test_a_company_machine_keeps_its_owner_and_an_unknown_one_has_none(self):
        sid = str(uuid.uuid4())
        self.assertEqual(si.upsert_server(sid, {"hostname": "db-prod-01"})["owner"], "Database")
        self.assertIsNone(si.upsert_server(sid, {"hostname": "scratch-box"})["owner"])

    def test_company_usage_comes_from_the_lab_and_is_empty_without_one(self):
        items = {i["name"]: i for i in company.snapshot(self.user)["items"]}
        self.assertEqual((items["web-prod-01"]["cpu"], items["web-prod-01"]["memory"]), ([], []))


@override_settings(CACHES=LOCMEM)
class DatacenterReachTests(SimStoreTestCase):
    def test_a_failed_floor_part_shows_in_dmesg_and_a_dead_server_in_monitoring(self):
        sid = str(self._session().id)
        datacenter_engine.get_state(sid)
        entry = datacenter_engine._load(sid)
        server = next(s for s in entry["state"]["servers"] if s["hostname"] == "gpu-node-01")
        server["components"]["gpu"] = "failed"
        server["power_state"] = "off"
        datacenter_engine._save(sid, entry)

        self.assertTrue(any("Xid" in line for line in datacenter_bridge.kernel_lines(sid, "gpu-node-01")))
        state = {"prometheus": {"targets": []}}
        monitoring_engine._merge_hardware(state, sid)
        health = {t["labels"]["host"]: t["health"] for t in state["prometheus"]["targets"]}
        self.assertEqual(health["gpu-node-01"], "down")

        server["components"]["gpu"] = "healthy"
        datacenter_engine._save(sid, entry)
        self.assertFalse(any("Xid" in line for line in datacenter_bridge.kernel_lines(sid, "gpu-node-01")))
