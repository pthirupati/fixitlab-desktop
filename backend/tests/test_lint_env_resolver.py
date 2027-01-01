"""Environment-resolver lint rules for scenario.yaml."""

import importlib.util
import sys
from pathlib import Path

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

_spec = importlib.util.spec_from_file_location(
    "lint_scenarios",
    ROOT / "scripts" / "lint_scenarios.py",
)
_mod = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(_mod)
_env_resolver_errors = _mod._env_resolver_errors


class LintScenarioTests(SimpleTestCase):
    def test_vmware_link_rejects_datacenter_hosted(self):
        errs = _env_resolver_errors(
            {
                "slug": "add-second-nic",
                "vmware_link": True,
                "hosted_as": "datacenter",
                "simulation_type": "vmware",
            },
            Path("scenarios/vmware/add-second-nic/scenario.yaml"),
        )
        assert any("hosted_as=datacenter" in e or "expected vmware" in e for e in errs)


    def test_aws_consoles_must_include_aws(self):
        errs = _env_resolver_errors(
            {
                "slug": "academy-aws-001-learn-ec2",
                "simulation_type": "aws",
                "consoles": ["terminal"],
            },
            Path("scenarios/aws/academy-aws-001-learn-ec2/scenario.yaml"),
        )
        assert any("omit `aws`" in e for e in errs)


    def test_ok_when_aligned(self):
        errs = _env_resolver_errors(
            {
                "slug": "academy-aws-001-learn-ec2",
                "simulation_type": "aws",
                "hosted_as": "aws",
                "consoles": ["aws", "terminal"],
            },
            Path("scenarios/aws/academy-aws-001-learn-ec2/scenario.yaml"),
        )
        assert errs == [], errs


    def test_identifiers_are_not_platform_framing(self):
        for text in ("Delete the stack demo-site.", "src=/video/demo.mp4", "Install nvml-mock first."):
            assert not _mod.BANNED_LEARNER.search(_mod._SAFE_PHRASES.sub("", text)), text
        for text in ("This is a demo.", "A simulated host.", "the mock server", "Run it in the simulator"):
            assert _mod.BANNED_LEARNER.search(_mod._SAFE_PHRASES.sub("", text)), text


    def test_every_scenario_passes_the_content_lint(self):
        failed = {
            str(path.relative_to(ROOT)): errs
            for path in _mod.iter_scenario_files([ROOT / "scenarios"])
            if (errs := _mod.lint_file(path))
        }
        assert not failed, f"{len(failed)} files fail scripts/lint_scenarios.py: {dict(list(failed.items())[:10])}"
