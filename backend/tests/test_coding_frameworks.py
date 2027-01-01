"""The React and Node tracks teach React and Node: every lab's reference passes and its starter compiles and fails,
on Node and on the WebAssembly route (QuickJS), and the YAML that ships matches the tables it was written from.

The WebAssembly half needs ``python packaging/fetch_wasm.py``; FIXITLAB_REQUIRE_WASM=1 makes its absence a failure.
"""
import os
import re
import shutil
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

import yaml
from django.conf import settings
from django.test import SimpleTestCase, override_settings

from apps.labs.code_exec import compose_user_code_from_files, grade_submission, resolve_runtime
from common import wasm_sandbox

ROOT = Path(settings.BASE_DIR).parent
sys.path.insert(0, str(ROOT / "scripts"))
import dev_coding_common  # noqa: E402
from build_coding_labs import load, reference_files  # noqa: E402

RUNTIMES = {"react": "react", "nodejs": "node-api"}
_USES = {
    "react": re.compile(r"<[A-Za-z>]|\buse[A-Z]\w*\("),
    # A Node module, the process or an emitter, or the request / response objects of an HTTP server.
    "nodejs": re.compile(r"require\('(fs|path|events|stream|http|crypto)[/']|\bproc(ess)?\.|\.(on|once|emit|off)\(|\bre[qs]\."),
}


def _labs(tech):
    for lab in load(tech):
        path = ROOT / "scenarios" / tech / lab["slug"] / "scenario.yaml"
        yield lab, yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.CSafeLoader)


def _grade(spec, files, only=None):
    tests = [{**t, "hidden": False} for t in spec["visible_tests"]] + [{**t, "hidden": True} for t in spec["hidden_tests"]]
    return grade_submission(resolve_runtime(spec), compose_user_code_from_files(files, spec["entrypoint"]),
                            tests, timeout=spec["timeout"])


class FrameworkLabContent(SimpleTestCase):
    def test_every_lab_is_covered_and_matches_its_table(self):
        for tech, runtime in RUNTIMES.items():
            shipped = {p.parent.name for p in (ROOT / "scenarios" / tech).glob("*/scenario.yaml")}
            self.assertEqual(shipped - set(dev_coding_common.references()), {x["slug"] for x in load(tech)}, tech)  # topic labs: test_topic_code_labs
            for lab, data in _labs(tech):
                with self.subTest(lab=lab["slug"]):
                    spec = data["coding_spec"]
                    self.assertEqual(spec["runtime"], runtime)
                    self.assertEqual(spec["files"][0]["content"], lab["starter"])
                    self.assertEqual(spec["visible_tests"] + spec["hidden_tests"], lab["tests"])
                    self.assertNotIn("guided_mode", data)

    def test_every_lab_uses_its_technology(self):
        used = {tech: sum(bool(_USES[tech].search(x["ref"])) for x in load(tech)) for tech in RUNTIMES}
        self.assertEqual(used["react"], len(load("react")), "React labs whose solution has no JSX or hook")
        # The rest of the Node track is plain async JavaScript as servers use it (pools, batching, leases).
        self.assertGreaterEqual(used["nodejs"], 110, "Node labs whose solution uses Node")


class _Solvable:
    def _check(self, tech):
        def one(pair):
            lab, data = pair
            spec = data["coding_spec"]
            start = {f["path"]: f["content"] for f in spec["files"]}
            problems = []
            good = _grade(spec, {**start, **reference_files(tech, lab)})
            if not good.all_passed:
                failed = [(o.name, o.message) for o in good.outcomes if not o.passed]
                problems.append(f"{lab['slug']}: reference fails: {good.error or failed}"[:400])
            stub = _grade(spec, start)
            if not stub.ran:
                problems.append(f"{lab['slug']}: starter does not compile: {stub.error}"[:400])
            elif stub.all_passed:
                problems.append(f"{lab['slug']}: starter already passes")
            return problems

        with ThreadPoolExecutor(max_workers=4) as pool:
            bad = [p for problems in pool.map(one, _labs(tech)) for p in problems]
        self.assertEqual(bad, [], f"{len(bad)} problems:\n" + "\n".join(bad[:40]))


@unittest.skipUnless(shutil.which("node"), "node is not installed here")
class FrameworkLabsOnNode(_Solvable, SimpleTestCase):
    def test_react(self):
        self._check("react")

    def test_nodejs(self):
        self._check("nodejs")


@unittest.skipUnless(os.environ.get("FIXITLAB_REQUIRE_WASM") == "1" or wasm_sandbox.available("javascript"),
                     "needs build/wasm (python packaging/fetch_wasm.py)")
@override_settings(LEARNER_CODE_SANDBOX=True, LEARNER_CODE_WASM=True, SANDBOX_DOCKER=False)
class FrameworkLabsOnWebAssembly(_Solvable, SimpleTestCase):
    def setUp(self):
        forced = mock.patch.dict(os.environ, {"FIXITLAB_LEARNER_ROUTE": "wasm"})
        forced.start()
        self.addCleanup(forced.stop)

    def test_react(self):
        self._check("react")

    def test_nodejs(self):
        self._check("nodejs")
