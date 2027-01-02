"""Every lab in the catalogue opens a screen it can be solved and graded from.

The screen is chosen by the lab page (frontend/src/utils/labSurface.js, run here with Node over the payload the status
endpoint sends). What a lab needs comes from its verified solution (tests/labsim/providers.py, the same one
tools/verify_labs.py applies): a console's actions, commands typed in the lab terminal, or code.
"""
from __future__ import annotations

import collections
import json
import shutil
import subprocess
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.test import TestCase

from apps.public_api.views import lab_page_scenario
from apps.question_bank.models import Scenario

ROOT = Path(settings.BASE_DIR).parent
SCRIPT = Path(__file__).parent / "data" / "lab_surfaces.mjs"
# A solution names its console by the URL of its actions; these two screens are called something else.
SCREEN_OF_ENGINE = {"": "vmware", "datascience": "datadashboard", "aiml": "agent"}


def load_yaml() -> dict:
    import yaml

    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    out = {}
    for path in sorted((ROOT / "scenarios").glob("*/*/scenario.yaml")):
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=loader)
        data["_tech"] = path.parts[-3]
        out[data["slug"]] = data
    return out


def surfaces(payloads: list[dict]) -> dict:
    node = shutil.which("node")
    if not node:
        raise AssertionError("Node is needed to run the lab page's choice of screen")
    done = subprocess.run([node, str(SCRIPT)], input=json.dumps(payloads), capture_output=True, encoding="utf-8",
                          timeout=600, check=False)
    if done.returncode:
        raise AssertionError(done.stderr[-2000:])
    return json.loads(done.stdout)


def needed(solution) -> tuple[str, set]:
    """(what the solution uses, the screens or consoles that give it)."""
    if solution.kind in ("code", "prompt"):
        return solution.kind, {"coding" if solution.kind == "code" else "prompt"}
    if solution.kind == "terminal":
        return "terminal", {"terminal"}
    if solution.kind == "engine":
        kind = SCREEN_OF_ENGINE.get(solution.console, solution.console)
        return f"{kind} console", {kind}
    # One ticket, several tools: every side. "linux" is the lab terminal; "vmware:2" is a second visit to vCenter.
    sides = {side.split(":")[0] for side in solution.data}
    return "cross", {"terminal" if side == "linux" else side for side in sides}


class EveryLabScreenTest(TestCase):
    _catalogue = None

    @classmethod
    def setUpTestData(cls):
        call_command("seed_scenarios", dir=str(ROOT / "scenarios"), verbosity=0)

    def setUp(self):
        # Worked out once for the class, inside a test so that a failure here is rolled back like any other.
        if EveryLabScreenTest._catalogue is None:
            from tests.labsim import providers

            authored = load_yaml()
            rows = list(Scenario.objects.filter(slug__in=list(authored)).select_related("technology")
                        .prefetch_related("tags"))
            EveryLabScreenTest._catalogue = (
                authored, rows, surfaces([lab_page_scenario(row) for row in rows]),
                providers.collect({s: d for s, d in authored.items() if d.get("is_active", True)}))
        self.yaml, self.rows, self.screens, self.solutions = EveryLabScreenTest._catalogue

    def report(self, bad: list[tuple[str, str]]):
        """Fail with one line per kind of mismatch, so a whole family reads as one."""
        groups = collections.defaultdict(list)
        for slug, why in bad:
            groups[(self.yaml[slug]["_tech"], why)].append(slug)
        lines = [f"{tech}: {why}: {len(slugs)} labs, e.g. {', '.join(sorted(slugs)[:4])}"
                 for (tech, why), slugs in sorted(groups.items())]
        self.assertFalse(bad, f"\n{len(bad)} labs\n" + "\n".join(lines))

    def test_the_whole_catalogue_is_looked_at(self):
        self.assertEqual(sorted(set(self.yaml) - set(self.screens)), [])
        unsolved = [s for s, d in self.yaml.items() if d.get("is_active", True) and s not in self.solutions]
        self.assertEqual(sorted(unsolved), [])

    def test_the_screen_offers_what_the_solution_uses(self):
        bad = []
        for slug, solution in self.solutions.items():
            if slug not in self.screens:
                continue
            shown = self.screens[slug]
            what, want = needed(solution)
            missing = want - set(shown["offered"])
            if missing:
                bad.append((slug, f"solved with {what}, opens {shown['screen']} without {'/'.join(sorted(missing))}"))
        self.report(bad)

    def test_a_console_lab_opens_on_its_console(self):
        bad = []
        for slug, solution in self.solutions.items():
            if slug not in self.screens or solution.kind != "engine":
                continue
            what, want = needed(solution)
            if self.screens[slug]["screen"] not in want:
                bad.append((slug, f"solved in the {what}, opens {self.screens[slug]['screen']}"))
        self.report(bad)

    def test_a_terminal_lab_opens_on_a_terminal(self):
        """The GPU node and Kubernetes consoles have their own terminal on the same machine; so does the Windows console,
        whose PowerShell runs the cmdlets of the graded Windows labs."""
        from apps.vmware_sim.windows_labs import LABS as windows

        self.report([(slug, f"solved with commands, opens {self.screens[slug]['screen']}")
                     for slug, solution in self.solutions.items()
                     if slug in self.screens and solution.kind == "terminal"
                     and self.screens[slug]["screen"] not in ("terminal", "gpu", "k8s")
                     and not (self.screens[slug]["screen"] == "windows" and windows.has_lab(slug))])

    def test_a_lab_opens_on_the_first_console_it_lists(self):
        self.report([(slug, f"lists {shown['declared']} first, opens {shown['screen']}")
                     for slug, shown in self.screens.items()
                     if shown["declared"] and shown["screen"] != shown["declared"]])

    def test_a_console_screen_has_a_lab_behind_it(self):
        """Consoles that only show something for a lab their engine knows."""
        from apps.vmware_sim.dcgpu_labs import LABS as dcgpu
        from apps.vmware_sim.gpu_labs import LABS as gpu
        from apps.vmware_sim.netlab_labs import LABS as netlab

        known = {"gpu": (gpu, dcgpu), "netlab": (netlab,)}
        self.report([(slug, f"the {shown['screen']} console has no lab of this name")
                     for slug, shown in self.screens.items()
                     if shown["screen"] in known and not any(r.has_lab(slug) for r in known[shown["screen"]])])
