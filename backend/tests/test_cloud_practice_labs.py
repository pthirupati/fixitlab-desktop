"""Composed cloud labs: every task is false untouched, the documented actions solve every lab, and faults do not leak
into each other."""

import importlib
import pathlib
import re
import uuid

from django.test import SimpleTestCase, override_settings

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "cloud-practice"}}
FRONTEND = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"
SIM = pathlib.Path(__file__).resolve().parents[1] / "apps" / "vmware_sim"
TECHS = [t for t in ("aws", "azure", "gcp", "openstack", "terraform") if (SIM / f"{t}_practice_faults.py").exists()]


def mod(name):
    return importlib.import_module(f"apps.vmware_sim.{name}")


class Driver:
    """Runs a lab through the engine's public entry points."""

    def __init__(self, tech, slug):
        self.tech, self.slug, self.sid = tech, slug, str(uuid.uuid4())
        self.engine = mod(f"{tech}_engine")
        self.family = mod(f"{tech}_labs_practice")
        self.engine.get_state(self.sid, slug)
        start = getattr(self.family, "start", None)
        if start:
            start(self.sid, slug)

    def run(self, steps):
        solve = getattr(self.family, "run_step", None)
        for step in steps:
            res = solve(self.sid, self.slug, step) if solve else self.engine.apply_action(self.sid, step[0], dict(step[1]))
            assert res.get("ok"), f"{self.slug}: {step} -> {res.get('error') or res}"

    def done(self):
        getattr(self.family, "settle", lambda sid: None)(self.sid)
        return {t["id"]: t["done"] for t in self.engine.lab_task_results(self.sid, self.slug)}

    def valid(self):
        getattr(self.family, "settle", lambda sid: None)(self.sid)
        return getattr(self.engine, f"validate_{self.tech}_lab")(self.sid, self.slug)


def solve(tech, sid, slug):
    """Apply the reference solution of one composed lab to a live session."""
    family = mod(f"{tech}_labs_practice")
    d = Driver.__new__(Driver)
    d.tech, d.slug, d.sid, d.engine, d.family = tech, slug, sid, mod(f"{tech}_engine"), family
    start = getattr(family, "start", None)
    if start:
        start(sid, slug)
    faults = mod(f"{tech}_practice_faults").BY_KEY
    for key in mod(f"{tech}_practice_map").MAP[slug]:
        d.run(faults[key].fix)
    getattr(family, "settle", lambda s: None)(sid)


@override_settings(CACHES=LOCMEM)
class ComposedLabsTest(SimpleTestCase):
    def test_no_two_labs_share_a_combination(self):
        for tech in TECHS:
            mapping = mod(f"{tech}_practice_map").MAP
            faults = mod(f"{tech}_practice_faults").BY_KEY
            self.assertGreaterEqual(len(faults), 18, tech)
            self.assertEqual(len({frozenset(k) for k in mapping.values()}), len(mapping), tech)
            self.assertTrue(all(len(k) in (2, 3) and len(set(k)) == len(k) for k in mapping.values()), tech)
            self.assertEqual({k for keys in mapping.values() for k in keys}, set(faults), f"{tech}: unused faults")

    def test_every_lab_starts_broken_and_its_documented_actions_solve_it(self):
        for tech in TECHS:
            faults = mod(f"{tech}_practice_faults").BY_KEY
            for slug, keys in mod(f"{tech}_practice_map").MAP.items():
                with self.subTest(slug=slug):
                    lab = Driver(tech, slug)
                    self.assertEqual(set(lab.done().values()), {False})
                    self.assertFalse(lab.valid()[0])
                    for i, key in enumerate(keys):
                        lab.run(faults[key].fix)
                        self.assertEqual(lab.done(), {k: keys.index(k) <= i for k in keys})
                    ok, why = lab.valid()
                    self.assertTrue(ok, why)

    def test_every_fix_action_has_a_frontend_caller(self):
        text = "\n".join(p.read_text(errors="ignore") for p in FRONTEND.rglob("*")
                         if p.suffix in (".js", ".jsx") and "test" not in p.name)
        for tech in TECHS:
            actions = {s[0] for f in mod(f"{tech}_practice_faults").FAULTS for s in f.fix if not isinstance(s, str) and not s[0].startswith("__")}
            missing = sorted(a for a in actions if not re.search(rf"['\"`]{a}['\"`]|\b{a}\b", text))
            self.assertEqual(missing, [], tech)


@override_settings(CACHES=LOCMEM)
class DocumentedCommandsTest(SimpleTestCase):
    def _run(self, tech, lab, command):
        if tech == "azure":
            res = lab.engine.run_command(lab.sid, command)
            self.assertTrue(res.get("ok"), f"{command}: {res.get('stderr') or res}")
            return
        import shlex
        from types import SimpleNamespace

        from apps.labs.provisioner.simulation import aws_cli

        shell = SimpleNamespace(state=SimpleNamespace(session_id=lab.sid, scenario_slug=lab.slug, env={}))
        out = aws_cli.run(shell, shlex.split(command))
        self.assertEqual(out.code, 0, f"{command}: {out}")

    def test_commands_in_the_solution_complete_their_task(self):
        for tech in ("aws", "azure"):
            faults = mod(f"{tech}_practice_faults").BY_KEY
            mapping = mod(f"{tech}_practice_map").MAP
            for key, f in faults.items():
                if not f.cli:
                    continue
                slug = next(s for s, keys in mapping.items() if key in keys)
                with self.subTest(tech=tech, fault=key):
                    lab = Driver(tech, slug)
                    for command in f.cli:
                        self._run(tech, lab, command)
                    getattr(lab.family, "settle", lambda sid: None)(lab.sid)
                    self.assertTrue(lab.done()[key])
