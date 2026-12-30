"""A lab named after a topic teaches and grades that topic.

Solvability (documented solution passes, untouched fails) is proven for every composed lab by the composed-lab tests."""

import importlib
import pathlib

import yaml
from django.test import SimpleTestCase

from apps.vmware_sim import practice_kit

ROOT = pathlib.Path(__file__).resolve().parents[2]
SIM = ROOT / "backend" / "apps" / "vmware_sim"


class TopicLabsTest(SimpleTestCase):
    def test_labs_plant_and_describe_their_named_topic(self):
        loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
        checked = 0
        for path in sorted(SIM.glob("*_practice_faults.py")):
            tech = path.name[:-len("_practice_faults.py")]
            module = importlib.import_module(f"apps.vmware_sim.{path.stem}")
            topics = getattr(module, "TOPICS", {})
            if not topics:
                continue
            mapping = importlib.import_module(f"apps.vmware_sim.{tech}_practice_map").MAP
            scenarios = {}
            for f in (ROOT / "scenarios" / tech).glob("*/scenario.yaml"):
                if practice_kit.series(f.parent.name) in topics:
                    scenarios[f.parent.name] = yaml.load(f.read_text(encoding="utf-8"), Loader=loader)
            self.assertTrue(scenarios, tech)
            for slug, data in scenarios.items():
                keys = topics[practice_kit.series(slug)]
                planted = [k for k in mapping[slug] if k in keys]
                with self.subTest(slug=slug):
                    self.assertGreaterEqual(len(planted), min(2, len(keys)))
                    for key in planted:
                        self.assertIn(module.BY_KEY[key].task, data["objectives"])
                checked += 1
        self.assertGreater(checked, 0)

    def test_pooled_labs_plant_their_named_topic(self):
        for tech, maps in (("windows", "win"), ("vmware", "vmware"), ("netlab", "net"), ("wireshark", "ws"), ("nmap", "nmap"),
                           ("peoplesoft", "psft")):
            module = importlib.import_module(f"apps.vmware_sim.{tech}_labs_practice")
            mapping = importlib.import_module(f"apps.vmware_sim.practice_{maps}_map").MAP
            for slug, keys in mapping.items():
                topic = practice_kit.series(slug)
                if topic in module.TOPICS:
                    with self.subTest(slug=slug):
                        wanted = module.TOPICS[topic]
                        self.assertGreaterEqual(len([k for k in keys if k in wanted]), min(2, len(wanted)))

    def test_workbench_labs_plant_their_named_topic(self):
        from apps.vmware_sim import practice_dso_labs as pl
        for slug, (tech, keys) in pl.MAP.items():
            topic = practice_kit.series(slug)
            if topic in pl.TOPICS[tech]:
                with self.subTest(slug=slug):
                    wanted = pl.TOPICS[tech][topic]
                    self.assertGreaterEqual(len([k for k in keys if k in wanted]), min(2, len(wanted)))

    def test_every_series_is_covered_or_declared_not_modelled(self):
        """A series named after a topic is either in its technology's TOPICS or says in its labs that the topic is not modelled."""
        loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
        covered = {
            "aws": set(importlib.import_module("apps.vmware_sim.aws_practice_faults").TOPICS),
            "grafana": set(importlib.import_module("apps.vmware_sim.practice_grafana").TOPICS),
            "networking": set(importlib.import_module("apps.vmware_sim.netlab_labs_practice").TOPICS),
        }
        not_modelled = {"grafana": {"provisioning"}, "networking": {"tls", "packet-capture"}}
        # AWS series whose labs match their topic by the words on each fault instead of a TOPICS entry
        by_fault_words = importlib.import_module("apps.vmware_sim.aws_practice_faults").BY_KEY
        aws_map = importlib.import_module("apps.vmware_sim.aws_practice_map").MAP
        for tech, topics in covered.items():
            for f in sorted((ROOT / "scenarios" / tech).glob("academy-*/scenario.yaml")):
                slug = f.parent.name
                name = practice_kit.series(slug)
                with self.subTest(slug=slug):
                    if name in not_modelled.get(tech, ()):
                        data = yaml.load(f.read_text(encoding="utf-8"), Loader=loader)
                        self.assertIn("not modelled", " ".join(data["limitations"]))
                    elif tech == "aws" and name not in topics:
                        self.assertTrue(any(name in by_fault_words[k].topics for k in aws_map.get(slug, [])), name)
                    else:
                        self.assertIn(name, topics)

    def test_loki_datasource_fault_is_solved_only_by_its_fix(self):
        from apps.vmware_sim import practice_grafana as pg
        for key in pg.TOPICS["loki"]:
            with self.subTest(key=key):
                mon = {"world": {"hosts": {}}}
                pg.MUT[key]["world"](mon["world"])
                for which, ok in (("brk", False), ("ref", True)):
                    graf = {"datasources": []}
                    pg.MUT[key][which](graf)
                    self.assertEqual(pg.G.ds_test(mon, graf["datasources"][0])[0], ok)

    def test_planned_labs_plant_their_named_topic(self):
        for tech in ("docker", "grafana", "kubernetes", "opentelemetry", "prometheus", "service_mesh"):
            topics = importlib.import_module(f"apps.vmware_sim.practice_{tech}").TOPICS
            plan = importlib.import_module(f"apps.vmware_sim.practice_{tech}_plan").PLAN
            self.assertTrue(any(practice_kit.series(s) in topics for s in plan), tech)
            for slug, keys in plan.items():
                if practice_kit.series(slug) in topics:
                    with self.subTest(slug=slug):
                        wanted = topics[practice_kit.series(slug)]
                        self.assertGreaterEqual(len([k for k in keys if k in wanted]), min(2, len(wanted)))
