"""The 90 task-graded prompt labs: the shipped file matches the spec, the untouched lab fails, the reference passes, and
neither keyword stuffing nor another lab's reference gets through."""
from __future__ import annotations

import sys
from pathlib import Path

import yaml
from django.conf import settings
from django.test import SimpleTestCase

ROOT = Path(settings.BASE_DIR).parent
sys.path.insert(0, str(ROOT / "scripts"))
import prompt_lab_author as AUTH  # noqa: E402
from prompt_specs import LABS  # noqa: E402

from apps.labs.prompt_eval import evaluate_course, evaluate_prompt  # noqa: E402


def _shipped(slug: str) -> dict:
    return yaml.safe_load((ROOT / "scenarios" / "prompt-engineering" / slug / "scenario.yaml").read_text(encoding="utf-8"))


def _words(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _words(item)
    elif isinstance(value, list):
        for item in value:
            yield from _words(item)
    else:
        yield str(value)


class PromptTaskLabTests(SimpleTestCase):
    def test_every_lab_ships_as_specified_and_is_scored(self):
        self.assertEqual(len(LABS), 90)
        self.assertEqual(len({lab["title"] for lab in LABS.values()}), 90)
        for slug, lab in LABS.items():
            data = _shipped(slug)
            self.assertIsNot(data.get("is_active"), False, slug)
            self.assertNotIn("retired_reason", data, slug)
            self.assertEqual(AUTH.apply(dict(data), lab), data, f"{slug}: re-run scripts/prompt_lab_author.py")
            self.assertTrue(data["hints"][-1]["content"].startswith(f"Reference solution ({lab['exercise']}):\n"), slug)

    def test_untouched_fails_and_reference_passes(self):
        for slug, lab in LABS.items():
            config = _shipped(slug)["coding_spec"]["prompt_config"]
            starter = config["exercises"][0]["starter"]
            self.assertFalse(evaluate_course(config, {lab["exercise"]: starter})["all_passed"], slug)
            verdict = evaluate_course(config, {lab["exercise"]: lab["reference"]})
            self.assertTrue(verdict["all_passed"], (slug, verdict["results"]))

    def test_another_labs_reference_does_not_pass(self):
        passed = [(a, b) for a, one in LABS.items() for b, other in LABS.items()
                  if a != b and evaluate_prompt(one["reference"], {"task": other["task"]}).passed]
        self.assertEqual(passed, [])

    def test_keyword_stuffing_does_not_pass(self):
        generic = ("You are a helpful technical tutor for a developer audience. Explain the specific task step by step, answer "
                   "only from the context, and list the result as bullet points in under 80 words for a beginner.")
        everything = "\n".join(lab["reference"] for lab in LABS.values())
        for slug, lab in LABS.items():
            cues = " ".join(_words(lab["task"]))
            for attempt in (cues, f"You are an expert. Please do the following for me and use all of these: {cues}",
                            lab["goal"], generic, everything, "help me"):
                self.assertFalse(evaluate_prompt(attempt, {"task": lab["task"]}).passed, (slug, attempt[:80]))

    def test_one_missing_requirement_fails(self):
        for slug, lab in LABS.items():
            lines = lab["reference"].splitlines()
            short = "\n".join(lines[:-1])
            self.assertFalse(evaluate_prompt(short, {"task": lab["task"]}).passed, slug)

    def test_a_template_cannot_reach_python_or_exhaust_the_server(self):
        task = next(lab["task"] for lab in LABS.values() if lab["task"]["type"] == "template")
        for attack in ("{{ ''.__class__.__mro__ }}", "{{ 'a' * 1000000000 }}", "{{ 9 ** 999999999 }}",
                       "{% for i in range(10**9) %}{% endfor %}"):
            self.assertFalse(evaluate_prompt(attack, {"task": task}).passed, attack)
