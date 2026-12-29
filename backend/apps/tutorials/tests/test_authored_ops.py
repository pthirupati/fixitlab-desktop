import re
from collections import defaultdict
from io import StringIO

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from apps.tutorials import authored_ops
from apps.tutorials.completeness import CALLOUT_RE, SHELL_WITH_OUTPUT_RE, TABLE_RE, enrich_body, validate_tutorial
from apps.tutorials.models import Tutorial

GUIDES = ("ansible-automation-introduction", "git-version-control-essentials", "simulation-engine-zero-to-hero")
COURSES = """bitbucket-git cloudformation-iac containerd-runtime cybersecurity elk-stack fixitlab-simulation
github-actions-ci gitlab-cicd-pipelines grafana-visualization iam-identity jaeger-tracing loki-logging
openshift-platform packer-images podman-containers prometheus-grafana pulumi-iac siem-engineering tempo-tracing""".split()


class AuthoredLessonFormatTests(SimpleTestCase):
    def test_each_lesson_is_complete(self):
        problems = []
        for slug, lesson in authored_ops.lessons().items():
            sections = lesson["sections"]
            keys = defaultdict(list)
            for section in sections:
                for name, items in section["keys"].items():
                    keys[name] += items
            text = "\n\n".join(s["body"] for s in sections)
            missing = [name for name, ok in {
                "summary": lesson["summary"],
                "diagram": keys["diagrams"],
                "two examples": len(keys["examples"]) >= 2,
                "command with output": SHELL_WITH_OUTPUT_RE.search(text),
                "three failures": len(keys["failures"]) >= 3,
                "five questions": len(lesson["quiz"]) == 5,
                "table": TABLE_RE.search(sections[1]["body"]),
                "two callouts": len(CALLOUT_RE.findall(text)) >= 2,
                "depth": len(text.split()) >= 500,
                "every section": all(len(s["body"].split()) > 20 for s in sections),
                "closed code blocks": all(s["body"].count("```") % 2 == 0 for s in sections),
            }.items() if not ok]
            if missing:
                problems.append(f"{slug}: {', '.join(missing)}")
        self.assertEqual(problems, [])

    def test_nothing_is_repeated_between_lessons(self):
        seen = defaultdict(set)
        for slug, lesson in authored_ops.lessons().items():
            for section in lesson["sections"]:
                prose = re.sub(r"(?s)```.*?```", "", section["body"] + "\n\n" + section["rich"])
                for line in prose.splitlines():
                    if len(line) > 90 and not line.startswith(("|", "#")):
                        seen[line.strip()].add(slug)
            for question in lesson["quiz"]:
                seen[question["question"]].add(slug)
        self.assertEqual({k: sorted(v) for k, v in seen.items() if len(v) > 1}, {})


class AuthoredLessonSeedTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_tutorials", stdout=StringIO(), stderr=StringIO())

    def test_every_thin_tutorial_is_written_and_no_lesson_is_orphaned(self):
        written = set(authored_ops.lessons())
        seeded = set(Tutorial.objects.values_list("slug", flat=True))
        wanted = set(GUIDES) | set(Tutorial.objects.filter(
            course_slug__in=[f"{c}-zero-hero" for c in COURSES]).values_list("slug", flat=True))
        self.assertEqual(sorted(wanted - written), [])
        self.assertEqual(sorted(written - seeded), [])

    def test_seeded_lessons_are_not_padded_and_pass_the_gate(self):
        problems = []
        for tutorial in Tutorial.objects.filter(slug__in=authored_ops.lessons()).prefetch_related("sections"):
            lesson = authored_ops.lessons()[tutorial.slug]
            sections = list(tutorial.sections.all())
            stored = [s.body for s in sections]
            if stored != [s["body"] for s in lesson["sections"]]:
                problems.append(f"{tutorial.slug}: stored text differs from the file")
            elif [enrich_body(tutorial.topic, tutorial.title, s.body, heading=s.heading) for s in sections] != stored:
                problems.append(f"{tutorial.slug}: padded when served")
            elif len(sections[4].quiz_json.get("questions", [])) != 5:
                problems.append(f"{tutorial.slug}: quiz not stored")
            # Which lab a topic links to is decided elsewhere, not by the written text.
            gaps = [g for g in validate_tutorial(tutorial).gaps if "linked lab" not in g]
            if gaps and tutorial.course_slug:
                problems.append(f"{tutorial.slug}: {gaps}")
        self.maxDiff = None
        self.assertEqual(problems, [])
