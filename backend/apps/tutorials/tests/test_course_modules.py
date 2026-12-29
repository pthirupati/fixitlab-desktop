"""Every course module is one written, topic-specific lesson: nothing empty, nothing stamped out."""
import re
from collections import defaultdict
from io import StringIO

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from apps.tutorials.completeness import validate_tutorial
from apps.tutorials.management.commands.course_catalog import SECTION_HEADINGS, all_course_definitions
from apps.tutorials.models import Tutorial
from apps.tutorials.track_tutorials import SIMULATOR_NOTE

# Sections whose text has to be about this module and no other.
COMPARED = ("key concepts", "walkthrough")
# Framing every generated track tutorial prints; it carries no subject matter.
FRAMING = (SIMULATOR_NOTE, "Work through the steps in order. Each one shows the commands and what they print.")
# What the lesson machine printed. Lessons that run the same command on the same machine show the same output.
# Track tutorials print every command's output the same way, under each step.
TRACK_OUTPUT = re.compile(r"```bash\n\$ .*?```", re.S)
SIMULATOR_OUTPUT = re.compile(r"#### Run it in the simulator.*?(?=\n#{1,3} |\Z)", re.S)
# Shorter blocks (a sub-heading, a one-line command) may honestly recur.
MIN_BLOCK = 80
_FENCE = re.compile(r"(```.*?```)", re.S)


def blocks(body: str) -> list[str]:
    """Whole fenced blocks, and the paragraphs, bullets and table rows between them."""
    out = []
    for piece in _FENCE.split(body or ""):
        out += [piece] if piece.startswith("```") else re.split(r"\n\s*\n|\n(?=[-|] |\d+\. )", piece)
    return [b.strip() for b in out if b.strip()]


def repeated_blocks(modules) -> dict[str, list[str]]:
    """{block: slugs} for text shared by modules on different subjects.

    ``modules`` is (slug, title, topic, [(heading, body), ...]). The module's own title and topic are blanked
    first, so a template that only swaps the names in is still one block.
    """
    seen: dict[str, dict[str, str]] = defaultdict(dict)
    for slug, title, topic, sections in modules:
        subject = title.split(": ", 1)[-1]
        for heading, body in sections:
            if not any(word in heading.lower() for word in COMPARED):
                continue
            if slug.startswith("track-"):
                body = TRACK_OUTPUT.sub("", body)
            for block in blocks(SIMULATOR_OUTPUT.sub("", body)):
                if block in FRAMING:
                    continue
                key = block.lower()
                for name in (title, subject, topic):
                    if name:
                        key = key.replace(name.lower(), "~")
                key = " ".join(key.split())
                if len(key) >= MIN_BLOCK:
                    seen[key][slug] = subject.lower()
    return {key[:160]: sorted(found) for key, found in seen.items() if len(set(found.values())) > 1}


class RepeatedBlockCheckTests(SimpleTestCase):
    def test_catches_a_template_with_the_names_swapped(self):
        line = ("Draw control plane against data plane for {}, label every dependency and write down what "
                "breaks when each one fails.")
        modules = [(slug, f"X: {name}", "X", [("Key concepts", line.format(name))])
                   for slug, name in (("a", "IAM roles"), ("b", "VPC design"))]
        self.assertEqual(list(repeated_blocks(modules).values()), [["a", "b"]])


class CourseModuleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_tutorials", stdout=StringIO(), stderr=StringIO())
        cls.courses = list(Tutorial.objects.exclude(course_slug="").prefetch_related("sections"))

    def test_no_walkthrough_or_key_concept_text_is_shared_between_subjects(self):
        found = repeated_blocks(
            (t.slug, t.title, t.topic, [(s.heading, s.body) for s in t.sections.all()]) for t in self.courses)
        self.maxDiff = None
        self.assertEqual(found, {})

    def test_catalog_modules_have_six_written_sections(self):
        catalog = {c["course_slug"] for c in all_course_definitions()}
        problems = []
        for tutorial in self.courses:
            if tutorial.course_slug not in catalog:
                continue
            headings = [s.heading for s in tutorial.sections.all()]
            if headings != list(SECTION_HEADINGS):
                problems.append(f"{tutorial.slug}: sections {headings}")
            gaps = [g for g in validate_tutorial(tutorial).gaps if "linked lab" not in g]
            if gaps:
                problems.append(f"{tutorial.slug}: {gaps}")
        self.maxDiff = None
        self.assertEqual(problems, [])

    def test_courses_teach_their_own_tool(self):
        for topic, tool in (("Pulumi", "pulumi"), ("Packer", "packer"), ("Helm", "helm"),
                            ("Podman", "podman"), ("ArgoCD", "argocd")):
            walks = [s.body for t in self.courses if t.topic == topic
                     for s in t.sections.all() if "walkthrough" in s.heading.lower()]
            # A module about a file format may not run the tool; the course as a whole must be about it.
            using = sum(tool in body.lower() for body in walks)
            self.assertGreaterEqual(using, 0.7 * len(walks), f"{topic}: {using}/{len(walks)}")
            self.assertTrue(walks, topic)
