"""The topic fault families behind the NetApp, Dell EMC, Commvault and data-centre combined-ticket labs."""
from __future__ import annotations

import collections
import re
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase

from apps.vmware_sim import commvault_engine, datacenter_engine, dellemc_engine, netapp_engine
from apps.vmware_sim import infra_fault_kit as kit
from apps.vmware_sim import practice_composites

ENGINES = {"netapp": netapp_engine, "dellemc": dellemc_engine, "commvault": commvault_engine, "datacenter": datacenter_engine}


def _topic(slug: str) -> str:
    return re.sub(r"^academy-[a-z-]+?-\d{3}-[a-z]+-|-\d+$", "", slug)


class TopicFaultFamilyTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def _session(self, engine: str, fault) -> str:
        sim = ENGINES[engine]
        sid = str(uuid.uuid4())
        sim.get_state(sid, "")
        entry = sim._load(sid)
        state = entry["state"]
        if engine == "datacenter":
            from apps.vmware_sim import datacenter_labs as dl
            dl.clean_floor(state)
            state["graded"], state["broken"] = True, {}
        fault.setup(state)
        if engine == "netapp":
            from apps.vmware_sim.netapp_objects import ensure_objects
            from apps.vmware_sim.netapp_storage import ensure_storage
            ensure_objects(state)
            ensure_storage(state)
        sim._save(sid, entry)
        return sid

    def test_every_fault_fails_untouched_and_passes_after_its_steps(self):
        for engine, sim in ENGINES.items():
            for key, fault in kit.load(engine).items():
                with self.subTest(fault=key):
                    cache.clear()
                    sid = self._session(engine, fault)
                    state = sim._load(sid)["state"]
                    self.assertFalse([t[0] for t in fault.tasks if t[3](state)[0]], "a task is done untouched")
                    for keep in fault.constraints:
                        self.assertTrue(keep(state)[0], keep(state)[1])
                    kit.solve(sim, sid, fault)
                    ok, why = kit.validator(fault)(sim._load(sid)["state"])
                    self.assertTrue(ok, why)

    def test_variants_of_a_family_are_different_tickets(self):
        for engine in ENGINES:
            families = collections.defaultdict(list)
            for fault in kit.load(engine).values():
                families[fault.family].append(fault.ticket)
            for name, tickets in families.items():
                self.assertEqual(len(set(tickets)), len(tickets), f"{engine} {name}")

    def test_every_combined_lab_grades_its_slug_topic(self):
        """A lab of one of these engines names a topic in its slug; both its parts must be faults of that topic."""
        import importlib.util
        import sys
        from pathlib import Path
        scripts = Path(__file__).resolve().parents[2] / "scripts"
        sys.path.insert(0, str(scripts))
        spec = importlib.util.spec_from_file_location("retopic_composites", scripts / "retopic_composites.py")
        retopic = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(retopic)
        faults = {engine: kit.load(engine) for engine in ENGINES}
        table = {s: e for s, e in practice_composites.table().items() if e["engine"] in ENGINES}
        self.assertGreaterEqual(len(table), 595)
        seen = set()
        for slug, entry in table.items():
            self.assertEqual(retopic.on_topic(entry["engine"], slug, entry["parts"], faults[entry["engine"]]), 2,
                             f"{slug} ({_topic(slug)}): {entry['parts']}")
            seen.add(frozenset(entry["parts"]))
        self.assertEqual(len(seen), len(table), "two labs have the same pair of faults")
