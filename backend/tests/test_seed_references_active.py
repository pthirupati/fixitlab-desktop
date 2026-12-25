"""Learner-facing seed content must never point at a retired or missing scenario.

A retired scenario has ``is_active: false`` in its ``scenario.yaml``; content is kept. Journey steps,
project stages / validation hooks / prose pointers, certification objectives,
tutorial "linked lab" defaults and the landing-page onboarding CTA that still named
a retired slug sent learners to a lab they could not start (and, for tutorials, a lab
they had to solve to finish).

The ground truth is the ``scenarios/`` tree itself (read-only; data-science is only
read, never written), so the retired set cannot drift from a hand-kept list.

Layers:
  * static     - the seed data structures / yaml / jsx are scanned directly.
  * DB-backed  - the real seed commands run into the test DB over a catalog built
                 from the same yaml (active AND retired), and the resulting rows are
                 checked.
"""

from __future__ import annotations

import glob
import json
import os
import re
import unittest
from unittest import mock

import yaml
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.utils.text import slugify

from apps.question_bank.management.commands import seed_learning_journeys, seed_projects
from apps.question_bank.models import (
    JourneyStep,
    Project,
    ProjectStage,
    ProjectTask,
    Scenario,
    Technology,
)
from apps.question_bank.retired_scenario_map import RETIRED_SCENARIO_MAP, repoint, replacement_for

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCENARIOS_DIR = os.path.join(REPO_ROOT, "scenarios")
CERT_DATA_DIR = os.path.join(
    REPO_ROOT, "backend", "apps", "certifications", "management", "commands", "data"
)
FRONTEND_SRC = os.path.join(REPO_ROOT, "frontend", "src")

_TOKEN = re.compile(r"[A-Za-z0-9_.-]+")


def _load_inventory():
    """slug -> (technology, is_active) exactly as seed_scenarios resolves a slug."""
    inv: dict[str, tuple[str, bool]] = {}
    rows: list[dict] = []
    for path in glob.glob(os.path.join(SCENARIOS_DIR, "*", "*", "scenario.yaml")):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = yaml.safe_load(fh) or {}
        except Exception:
            continue
        slug = data.get("slug") or os.path.basename(os.path.dirname(path))
        tech = str(data.get("technology") or os.path.basename(os.path.dirname(os.path.dirname(path))))
        active = data.get("is_active", True) is not False
        inv[slug] = (tech, active)
        rows.append({
            "slug": slug,
            "tech": tech,
            "active": active,
            "title": str(data.get("title") or slug),
            "category": str(data.get("category") or "Core Skills"),
            "difficulty": data.get("difficulty") if data.get("difficulty") in ("easy", "medium", "hard", "expert") else "easy",
        })
    return inv, rows


INVENTORY, INVENTORY_ROWS = _load_inventory()
ACTIVE = {s for s, (_, a) in INVENTORY.items() if a}
RETIRED = {s for s, (_, a) in INVENTORY.items() if not a}


def _retired_tokens(text: str) -> set[str]:
    return {t.strip(".-") for t in _TOKEN.findall(text)} & RETIRED


def _strings(obj):
    """Every string inside a nested seed structure (keys excluded)."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _strings(v)


class InventorySanityTests(SimpleTestCase):
    def test_inventory_is_loaded(self):
        # Guards every assertion below against passing vacuously on an empty tree.
        self.assertGreater(len(ACTIVE), 8000)


class RetiredScenarioMapTests(SimpleTestCase):
    def test_every_key_is_a_retired_scenario(self):
        wrong = sorted(s for s in RETIRED_SCENARIO_MAP if s not in RETIRED)
        self.assertEqual(wrong, [], f"mapping keys that are not retired scenarios: {wrong}")

    def test_every_replacement_is_an_active_scenario_of_the_same_technology(self):
        bad = []
        for old, (new, reason) in RETIRED_SCENARIO_MAP.items():
            self.assertTrue(reason and "\n" not in reason, f"{old}: needs a one-line reason")
            if new is None:
                continue
            if new not in ACTIVE:
                bad.append(f"{old} -> {new}: replacement is not an active scenario")
            elif INVENTORY[new][0].lower() != INVENTORY[old][0].lower():
                bad.append(f"{old} [{INVENTORY[old][0]}] -> {new} [{INVENTORY[new][0]}]: technology differs")
        self.assertEqual(bad, [], "\n".join(bad))

    def test_replacements_are_never_themselves_retired_or_chained(self):
        chained = sorted(
            f"{old} -> {new}" for old, (new, _) in RETIRED_SCENARIO_MAP.items()
            if new and new in RETIRED_SCENARIO_MAP
        )
        self.assertEqual(chained, [])

    def test_helpers(self):
        sample = {"old-moved": ("new-lab", "same topic"), "old-gone": (None, "no replacement")}
        patcher = mock.patch.dict(RETIRED_SCENARIO_MAP, sample)
        patcher.start()
        self.addCleanup(patcher.stop)
        some_old, some_new = "old-moved", "new-lab"
        self.assertEqual(replacement_for(some_old), some_new)
        self.assertEqual(replacement_for("lx-acl-shared-dir"), "lx-acl-shared-dir")
        self.assertEqual(repoint([some_old, some_new, "lx-acl-shared-dir"]), [some_new, "lx-acl-shared-dir"])
        self.assertEqual(repoint(["old-gone"]), [])


class SeedDataStaticTests(SimpleTestCase):
    """The authored data structures themselves (no DB)."""

    def test_journey_scenario_refs_are_active(self):
        bad = []
        for journey in seed_learning_journeys.JOURNEYS:
            for step in journey["steps"]:
                if step["kind"] != "scenarios":
                    continue
                refs = step.get("refs") or []
                if not refs:
                    bad.append(f"{journey['slug']}: scenarios step {step['title']!r} has no refs")
                bad += [
                    f"{journey['slug']}: {r} is {'retired' if r in RETIRED else 'missing'}"
                    for r in refs if r not in ACTIVE
                ]
        self.assertEqual(bad, [], "\n".join(bad))

    def test_journey_text_names_no_retired_slug(self):
        text = "\n".join(_strings(seed_learning_journeys.JOURNEYS))
        self.assertEqual(sorted(_retired_tokens(text)), [])

    def test_project_stage_and_validation_slugs_are_active(self):
        bad = []
        for project in seed_projects.PROJECTS:
            for stage in project.get("stages") or []:
                lab = stage.get("lab_scenario")
                if lab and lab not in ACTIVE:
                    bad.append(f"{project['slug']} stage {stage['order']} lab_scenario {lab}")
            for task in project.get("tasks") or []:
                vsc = task.get("validation_scenario")
                if vsc and vsc not in ACTIVE:
                    bad.append(f"{project['slug']} {task['jira_key']} validation_scenario {vsc}")
        self.assertEqual(bad, [], "\n".join(bad))

    def test_project_prose_names_no_retired_slug(self):
        hits = {}
        for project in seed_projects.PROJECTS:
            found = _retired_tokens("\n".join(_strings({k: v for k, v in project.items() if k != "slug"})))
            if found:
                hits[project["slug"]] = sorted(found)
        self.assertEqual(hits, {})

    def test_self_attested_capstone_stages_say_so(self):
        """CAP8 stages whose lab cannot validate the stage must state that in the text."""
        cap8 = next(p for p in seed_projects.PROJECTS if p["slug"] == "capstone-black-friday-sre-incident")
        by_order = {s["order"]: s for s in cap8["stages"]}
        tasks = {t["jira_key"]: t for t in cap8["tasks"]}
        for order, key in ((1, "CAP8-1"), (4, "CAP8-4"), (6, "CAP8-6")):
            self.assertNotIn("validation_scenario", tasks[key], f"{key} must not auto-validate")
            self.assertIn("Self-attested", by_order[order]["description"])

    def test_certification_yaml_references_only_active_scenarios(self):
        bad = []
        for path in sorted(glob.glob(os.path.join(CERT_DATA_DIR, "*.yaml"))):
            with open(path, "r", encoding="utf-8") as fh:
                spec = yaml.safe_load(fh) or {}
            for obj in spec.get("objectives", []):
                for slug in obj.get("scenarios") or []:
                    if slug not in ACTIVE:
                        bad.append(
                            f"{os.path.basename(path)}:{obj['code']} {slug} "
                            f"({'retired' if slug in RETIRED else 'missing'})"
                        )
        self.assertEqual(bad, [], "\n".join(bad))

    def test_tutorial_default_lab_is_active_or_unlinked(self):
        from apps.tutorials.completeness import default_linked_lab_slug
        from apps.tutorials.management.commands.course_catalog import all_course_definitions

        bad = []
        for topic in sorted({c["topic"] for c in all_course_definitions()}):
            slug = default_linked_lab_slug(topic)
            if slug and slug not in ACTIVE:
                bad.append(f"{topic} -> {slug}")
        self.assertEqual(bad, [], "\n".join(bad))

    def test_tutorial_topic_overrides_are_active(self):
        from apps.tutorials.completeness import _TOPIC_FIRST_LAB_OVERRIDES

        self.assertEqual([s for s in _TOPIC_FIRST_LAB_OVERRIDES.values() if s not in ACTIVE], [])

    def test_frontend_sources_name_no_retired_slug(self):
        # JiraTeamGuide keys an inert team-hint lookup by retired sim-rhel-* slugs: a
        # retired slug is never opened, so the entry is dead data rather than a link.
        allow = {"JiraTeamGuide.jsx"}
        hits = {}
        for root, dirs, files in os.walk(FRONTEND_SRC):
            dirs[:] = [d for d in dirs if d != "node_modules"]
            for name in files:
                if not name.endswith((".js", ".jsx", ".ts", ".tsx", ".json")):
                    continue
                if re.search(r"\.(test|spec)\.[jt]sx?$", name) or name in allow:
                    continue
                path = os.path.join(root, name)
                with open(path, "r", encoding="utf-8", errors="ignore") as fh:
                    found = _retired_tokens(fh.read())
                if found:
                    hits[os.path.relpath(path, REPO_ROOT)] = sorted(found)
        self.assertEqual(hits, {})

    @unittest.skipUnless(os.path.exists(os.path.join(FRONTEND_SRC, "pages", "home", "sections", "OnboardingSection.jsx")),
                         "this edition has no landing-page onboarding section")
    def test_onboarding_cta_labs_are_active(self):
        path = os.path.join(FRONTEND_SRC, "pages", "home", "sections", "OnboardingSection.jsx")
        with open(path, "r", encoding="utf-8") as fh:
            src = fh.read()
        labs = re.findall(r"firstLab:\s*'([^']+)'", src)
        self.assertGreaterEqual(len(labs), 4)
        self.assertEqual([s for s in labs if s not in ACTIVE], [])


class SeededRowsTests(TestCase):
    """Run the real seed commands over a catalog built from the scenario yaml."""

    @classmethod
    def setUpTestData(cls):
        techs = {}
        for row in INVENTORY_ROWS:
            slug = slugify(row["tech"]) or row["tech"]
            if slug not in techs:
                techs[slug] = Technology(name=row["tech"], slug=slug)
        # Technologies the seeders name that may have no scenario of their own.
        for p in seed_projects.PROJECTS:
            for slug in [p["technology_slug"]] + [s.get("technology_slug") for s in p.get("stages") or []]:
                if slug and slug not in techs:
                    techs[slug] = Technology(name=slug, slug=slug)
        for j in seed_learning_journeys.JOURNEYS:
            if j.get("primary_tech") and j["primary_tech"] not in techs:
                techs[j["primary_tech"]] = Technology(name=j["primary_tech"], slug=j["primary_tech"])
        # Names are unique too: guard against two slugs sharing a display name.
        seen_names = set()
        unique = []
        for t in techs.values():
            if t.name in seen_names:
                t.name = f"{t.name} ({t.slug})"
            seen_names.add(t.name)
            unique.append(t)
        Technology.objects.bulk_create(unique)
        by_slug = {t.slug: t for t in Technology.objects.all()}
        Scenario.objects.bulk_create([
            Scenario(
                technology=by_slug[slugify(r["tech"]) or r["tech"]],
                slug=r["slug"],
                title=r["title"][:255],
                category=r["category"][:100],
                difficulty=r["difficulty"],
                description="x",
                is_active=r["active"],
            )
            for r in INVENTORY_ROWS
        ], batch_size=1000)
        call_command("seed_learning_journeys", verbosity=0)
        call_command("seed_projects", verbosity=0)
        call_command("seed_certifications", verbosity=0)

    def test_journey_steps_resolve_to_active_scenarios(self):
        bad = []
        steps = JourneyStep.objects.filter(kind="scenarios")
        self.assertGreater(steps.count(), 10)
        for step in steps:
            self.assertTrue(step.ref_slugs, f"{step.journey.slug}: empty scenarios step {step.title!r}")
            for slug in step.ref_slugs:
                sc = Scenario.objects.filter(slug=slug).first()
                if sc is None or not sc.is_active:
                    bad.append(f"{step.journey.slug}: {slug}")
        self.assertEqual(bad, [])

    def test_journey_est_minutes_are_set_for_every_working_step(self):
        for step in JourneyStep.objects.exclude(kind="milestone"):
            self.assertTrue(step.est_minutes and step.est_minutes > 0, f"{step.journey.slug}: {step.title!r}")

    def test_project_stage_lab_validation_and_environment_are_active(self):
        self.assertTrue(ProjectStage.objects.exists())
        self.assertEqual(list(ProjectStage.objects.filter(lab_scenario__is_active=False)), [])
        self.assertEqual(list(ProjectTask.objects.filter(validation_scenario__is_active=False)), [])
        self.assertEqual(list(Project.objects.filter(lab_scenario__is_active=False)), [])

    def test_project_rows_name_no_retired_slug(self):
        hits = []
        for task in ProjectTask.objects.all():
            found = _retired_tokens(f"{task.description}\n{task.acceptance_criteria}\n{task.hint}")
            if found:
                hits.append(f"{task.project.slug} {task.jira_key}: {sorted(found)}")
        self.assertEqual(hits, [])

    def test_certification_links_are_all_active(self):
        from apps.certifications.models import TrackScenario

        self.assertTrue(TrackScenario.objects.exists())
        self.assertEqual(list(TrackScenario.objects.filter(scenario__is_active=False)), [])

    def test_reseed_drops_a_link_to_a_scenario_retired_since_the_last_seed(self):
        """update_or_create never deletes: a stale link/validation hook must be cleared."""
        from apps.certifications.models import TrackScenario

        link = TrackScenario.objects.select_related("scenario").first()
        link_scenario = link.scenario
        link_scenario.is_active = False
        link_scenario.save(update_fields=["is_active"])

        task = ProjectTask.objects.exclude(stage=None).exclude(validation_scenario=None).first()
        self.assertIsNotNone(task, "no seeded validation hook to retire")
        hook = task.validation_scenario
        hook.is_active = False
        hook.save(update_fields=["is_active"])

        call_command("seed_certifications", verbosity=0)
        call_command("seed_projects", verbosity=0)

        self.assertFalse(TrackScenario.objects.filter(scenario=link_scenario).exists())
        task.refresh_from_db()
        self.assertIsNone(task.validation_scenario)

    def test_seeds_are_json_serialisable_for_audit(self):
        # Keeps the audit helpers honest: the structures the tests walk are plain data.
        json.dumps(seed_learning_journeys.JOURNEYS)
