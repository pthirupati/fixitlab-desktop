"""The CMDB and the datacenter view against what the consoles really hold."""

from collections import Counter

from django.test import override_settings

from apps.itsm import company, estate, inventory
from apps.labs.provisioner.simulation import sim_store
from apps.vmware_sim import aws_engine, azure_engine, baremetal_engine, commvault_engine, datacenter_engine
from apps.vmware_sim import dellemc_engine, engine as vmware_engine, gcp_engine, k8s_engine
from apps.vmware_sim import netapp_engine, netlab_engine, openstack_engine, soc_engine

from .test_sim_store import LOCMEM, SimStoreTestCase

# The lists in a console's state whose rows are machines.
MACHINE_LISTS = {"vms", "instances", "servers", "clients", "machines", "nodes", "switches", "media_agents"}


def machine_names(value, path=()):
    """(where, name) of every row of a machine list anywhere in a console's state."""
    if isinstance(value, dict):
        for key, child in value.items():
            if key in MACHINE_LISTS and isinstance(child, list):
                for row in child:
                    name = isinstance(row, dict) and (row.get("hostname") or row.get("name"))
                    if isinstance(name, str) and name:
                        yield "/".join((*path, key)), name
            yield from machine_names(child, (*path, key))
    elif isinstance(value, list):
        for child in value:
            yield from machine_names(child, path)


def known_names(items):
    return {name for item in items for name in inventory.names_of(item)}


def missing_from(known, name):
    """Consoles may give the full name of a machine where the record holds the short one."""
    low = str(name).lower()
    return not {low, low.split(".")[0]} & known


@override_settings(CACHES=LOCMEM)
class ConsoleCoverageTests(SimStoreTestCase):
    def test_every_machine_a_console_holds_is_in_the_cmdb(self):
        sid = str(self._session().id)
        known = known_names(inventory.records())
        consoles = (vmware_engine, datacenter_engine, k8s_engine, aws_engine, azure_engine, gcp_engine,
                    openstack_engine, netapp_engine, commvault_engine, dellemc_engine, baremetal_engine, soc_engine,
                    netlab_engine)
        missing = []
        for console in consoles:
            state = console.get_state(sid)
            for where, name in machine_names(state.get("state", state)):
                if missing_from(known, name):
                    missing.append(f"{console.__name__.rsplit('.', 1)[-1]} {where}: {name}")
        rows = [r for r in sim_store.resources(sid) if r["kind"] in ("server", "vm", "hypervisor", "k8s_node", "backup_client")]
        self.assertTrue(rows)
        missing += [f"{r['engine']} {r['kind']}: {r['name']}" for r in rows if missing_from(known, r["name"])]
        self.maxDiff = None
        self.assertEqual(sorted(set(missing)), [])

    def test_opening_the_consoles_adds_no_record_the_seeds_did_not(self):
        sid = str(self._session().id)
        for console in (vmware_engine, datacenter_engine, k8s_engine, baremetal_engine):
            console.get_state(sid)
        made = [i["name"] for i in company.snapshot(self.user)["items"] if i["id"].startswith("found-")]
        self.assertEqual(made, [])


class InventoryShapeTests(SimStoreTestCase):
    def test_names_ids_and_addresses_are_unique(self):
        items = inventory.records()
        for field in ("id", "name"):
            repeated = [v for v, n in Counter(i[field].lower() for i in items).items() if n > 1]
            self.assertEqual(repeated, [], field)
        for field in ("ip", "mgmt_ip", "serial", "asset_tag"):
            counts = Counter((i["network"] if field == "ip" else "", i[field]) for i in items if i[field])
            self.assertEqual([v for v, n in counts.items() if n > 1], [], field)

    def test_no_two_consoles_give_one_address_to_two_machines(self):
        self.assertEqual(inventory.conflicts(), [])

    def test_terminals_and_the_cmdb_give_company_machines_the_same_address(self):
        by_name = {i["name"].split(".")[0]: i for i in inventory.records() if i["network"] == "company"}
        for name, address in (("app-prod-01", "10.20.30.45"), ("gpu-node-01", "10.20.40.10"), ("web-prod-01", "10.20.30.41")):
            self.assertEqual(by_name[name]["ip"], address, name)

    def test_every_relationship_points_at_a_record(self):
        items = inventory.records()
        ids = {i["id"] for i in items}
        for item in items:
            for ref in [*item["depends_on"], *item["powered_by"], *([item["hosted_on"]] if item["hosted_on"] else [])]:
                self.assertIn(ref, ids, item["name"])

    def test_every_physical_machine_is_complete_and_racked_without_overlap(self):
        items = inventory.records()
        taken = {}
        for item in items:
            if not item["physical"]:
                continue
            for field in ("owner", "vendor", "model", "serial", "asset_tag", "lifecycle", "environment"):
                self.assertTrue(item[field], f"{item['name']} has no {field}")
            at = item["location"]
            self.assertIsNotNone(at, item["name"])
            if at["u"] is None:
                continue
            self.assertTrue(item["mgmt_ip"], item["name"])
            for u in range(at["u"], at["u"] + at["height"]):
                self.assertTrue(1 <= u <= 48, f"{item['name']} U{u}")
                key = (item["site"], at["room"], at["rack"], u)
                self.assertNotIn(key, taken, f"{item['name']} and {taken.get(key)} share {key}")
                taken[key] = item["name"]

    def test_the_estate_is_large_and_on_every_site(self):
        items = inventory.records()
        kinds = Counter(i["kind"] for i in items if i["location"])
        self.assertGreater(kinds["server"] + kinds["hypervisor"] + kinds["gpu_server"], 400, kinds)
        for kind in ("gpu_server", "storage", "backup", "switch", "firewall", "load_balancer", "router", "pdu"):
            self.assertGreater(kinds[kind], 0, kind)
        self.assertEqual({s["id"] for s in estate.SITES} - {i["site"] for i in items if i["location"]}, set())
        self.assertLessEqual({"NVIDIA", "AMD"}, {i["vendor"] for i in items if i["kind"] == "gpu_server"})

    def test_the_datacenter_floor_and_the_cmdb_agree(self):
        by_name = {i["name"].split(".")[0]: i for i in inventory.records() if i["network"] == "company"}
        for server in datacenter_engine._base_state()["servers"]:
            item = by_name[server["hostname"]]
            self.assertEqual((item["location"]["rack"], item["location"]["u"]), (server["rack"], server["u_slot"]))
            self.assertEqual(item["serial"], server["inventory"]["serial"])
            self.assertEqual(item["model"], server["model"])

    def test_a_caller_cannot_change_the_shared_records(self):
        inventory.records()[0]["depends_on"].append("x")
        self.assertNotIn("x", inventory.records()[0]["depends_on"])
