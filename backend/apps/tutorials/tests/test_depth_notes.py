"""Additions to tutorials, labelled sample output and the gap measurement."""
import importlib.util
import json
from pathlib import Path

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from apps.tutorials import depth_notes, notes_dev
from apps.tutorials.models import Tutorial

ROOT = Path(__file__).resolve().parents[4]


def tool(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DepthNoteFormatTests(SimpleTestCase):
    def test_parse_rejects_what_would_break_a_page(self):
        good = "@@ a\n== concepts\n### Why\ntext\n"
        self.assertEqual(depth_notes.parse(good), {"a": [("concepts", "### Why\ntext")]})
        for bad in (good + good, "@@ a\n== nowhere\n### T\nx\n", "@@ a\n== concepts\nno heading\n",
                    "@@ a\n== concepts\n### T\n```bash\nls\n"):
            with self.assertRaises(ValueError):
                depth_notes.parse(bad)

    def test_each_part_goes_to_its_section_and_none_is_added(self):
        rows = [{"heading": h, "body": h} for h in ("Overview", "Key concepts", "Assessment")]
        parts = [(p, f"### {p}") for p in depth_notes.PARTS]
        depth_notes.notes()["x"] = parts
        self.addCleanup(depth_notes.notes().pop, "x")
        out = depth_notes.apply("x", rows)
        self.assertEqual([r["heading"] for r in out], [r["heading"] for r in rows])
        self.assertEqual(out[0]["body"], "Overview\n\n### overview")
        self.assertIn("### concepts", out[1]["body"])
        self.assertIn("### takeaways", out[1]["body"])
        self.assertEqual(out[2]["body"], "Assessment")
        self.assertEqual(rows[0]["body"], "Overview")

    def test_every_file_parses_and_no_passage_is_repeated(self):
        seen = {}
        for slug, parts in depth_notes.notes().items():
            for _, body in parts:
                for line in body.splitlines():
                    if len(line) > 110 and not line.startswith(("#", "|", " ", "$")):
                        self.assertEqual(seen.setdefault(line, slug), slug, line)


class SeedDataTests(SimpleTestCase):
    def test_headings_and_captions_fit_their_columns(self):
        """PostgreSQL refuses longer ones; SQLite, which the desktop uses, would not say."""
        for path in (ROOT / "backend/apps/tutorials/management/commands/data").glob("*.json"):
            for tutorial in json.loads(path.read_text(encoding="utf-8")):
                for section in tutorial.get("sections", []):
                    if isinstance(section, list):
                        for value in section[:1] + section[4:5]:
                            self.assertLessEqual(len(value), 200, f"{path.name}: {tutorial['slug']}")


class SampleOutputTests(SimpleTestCase):
    def test_hand_written_output_is_labelled_once(self):
        session = "```bash\n$ mvn test\nBUILD SUCCESS\n```"
        labelled = notes_dev.label_samples("java-zero-hero", session)
        self.assertEqual(labelled, f"{notes_dev.SAMPLE_LABEL}\n\n{session}")
        self.assertEqual(notes_dev.label_samples("java-zero-hero", labelled), labelled)

    def test_scripts_and_sessions_run_in_ci_are_not_labelled(self):
        for course, text in (("java-zero-hero", "```bash\n# build\nmvn test\n```"),
                             ("redis-caching-zero-hero", "```bash\n127.0.0.1:6379> PING\nPONG\n```")):
            self.assertEqual(notes_dev.label_samples(course, text), text)

    def test_checker_runs_exactly_the_unlabelled_redis_sessions(self):
        checker = tool("check_notes_dev_examples")
        name = "redis-caching-zero-hero"
        run = [b for b in checker.blocks(f"{name}.md", "bash") if notes_dev.is_run_in_ci(name, b)]
        chosen = [b for b in checker.blocks(f"{name}.md", "bash")
                  if b.startswith(checker.PROMPT) and not any(
                      x.startswith(("$ ", "10.0.0.", checker.PROMPT + "INFO", checker.PROMPT + "SLOWLOG",
                                    checker.PROMPT + "CONFIG REWRITE")) for x in b.split("\n"))]
        self.assertEqual(run, chosen)
        self.assertTrue(run)


class MeasureTests(SimpleTestCase):
    def setUp(self):
        self.tool = tool("measure_tutorial_gaps")

    def measured(self, body, heading="Key concepts"):
        rows = [{"course": "c", "topic": "Linux", "slug": "s", "title": "t", "level": "beginner",
                 "sections": [{"heading": "Overview", "body": "x"}, {"heading": heading, "body": body}]}]
        return self.tool.measure(rows)[0]["has"]

    def test_sub_headings_do_not_hide_how_it_works(self):
        words = "word " * 70
        has = self.measured(f"## Key concepts\n\n### How it works\n\n#### Names\n{words}")
        self.assertTrue(has["arch"])
        self.assertTrue(has["concept"])

    def test_output_after_a_blank_line_or_a_routeros_prompt(self):
        for session in ("$ Get-ClusterNode\n\nnode1 Up", "[admin@MikroTik] > /ip address print\n 0 ether1"):
            self.assertTrue(self.measured(f"```bash\n{session}\n```")["output"], session)
        self.assertFalse(self.measured("```bash\n$ ls\n$ pwd\n```")["output"])


class SeededDepthTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_tutorials", verbosity=0)

    def test_every_addition_reaches_a_seeded_tutorial(self):
        slugs = set(Tutorial.objects.values_list("slug", flat=True))
        self.assertEqual(sorted(set(depth_notes.notes()) - slugs), [])
        for slug, parts in depth_notes.notes().items():
            text = "\n\n".join(Tutorial.objects.get(slug=slug).sections.values_list("body", flat=True))
            for _, body in parts:
                self.assertIn(body, text, slug)
