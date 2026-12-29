"""The module quiz is built from the lesson: specific, plausible and stable."""

import re

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from apps.tutorials.models import Tutorial
from apps.tutorials.quiz_bank import build_module_quiz, quiz_for_tutorial

LESSON = [
    ("Common pitfalls & fixes", """## Common pitfalls & fixes

**1. The pod stays `Pending`.**

No node fits. Read the scheduler's events with `kubectl describe pod`.

**2. `CrashLoopBackOff` after a deploy.**

The process exits. Read the last run with `kubectl logs --previous`.

**3. The Service has no endpoints.**

The selector matches no ready Pod. Compare the labels.

**4. `ImagePullBackOff` on every replica.**

The image name or pull secret is wrong. Check the events.
""", "", "bash"),
    ("Practice & assess", """| Task | Command |
|---|---|
| List the nodes | `kubectl get nodes` |
| Read events | `kubectl get events` |
| Follow logs | `kubectl logs -f web` |
| Scale out | `kubectl scale deploy web --replicas=5` |

## Architecture, commands & reference

**9. Boilerplate that must never become a question.**

Ignored.
""", "", "bash"),
]


def assert_well_formed(case, quiz):
    case.assertEqual(quiz["pass_score"], 0.8)
    case.assertEqual(len(quiz["questions"]), 5)
    case.assertEqual(len({q["question"] for q in quiz["questions"]}), 5)
    for question in quiz["questions"]:
        options = question["options"]
        case.assertIn(len(options), (3, 4), question)
        case.assertEqual(len(set(options)), len(options), question)
        case.assertIn(question["answer"], range(len(options)))
        case.assertTrue(question["explanation"])
        case.assertNotIn("`", question["question"] + "".join(options))
        case.assertNotIn("**", question["question"] + "".join(options))


class QuizFromLessonTest(SimpleTestCase):
    def test_questions_and_distractors_come_from_the_lesson(self):
        quiz = build_module_quiz("Kubernetes", "Pods", LESSON)
        assert_well_formed(self, quiz)
        text = " ".join(body for _, body, _, _ in LESSON).replace("`", "")
        for question in quiz["questions"]:
            for option in question["options"]:
                self.assertIn(option, text)
        self.assertNotIn("Boilerplate", str(quiz))

    def test_the_marked_answer_is_the_right_one(self):
        fixes = {"The pod stays Pending": "No node fits", "CrashLoopBackOff": "The process exits",
                 "no endpoints": "selector matches", "ImagePullBackOff": "image name",
                 "List the nodes": "get nodes", "Read events": "get events",
                 "Follow logs": "logs -f", "Scale out": "scale deploy"}
        for question in build_module_quiz("Kubernetes", "Pods", LESSON)["questions"]:
            expected = [v for k, v in fixes.items() if k in question["question"]]
            self.assertEqual(len(expected), 1, question["question"])
            self.assertIn(expected[0], question["options"][question["answer"]])

    def test_is_deterministic(self):
        self.assertEqual(build_module_quiz("Kubernetes", "Pods", LESSON),
                         build_module_quiz("Kubernetes", "Pods", LESSON))

    def test_commented_commands_skip_comments_that_need_another_line(self):
        code = ("cd /etc        # jump to an absolute path\ncd ..          # go up one level\n"
                "pwd            # print the working directory\nls -la         # list including hidden files\n"
                "ls -al         # the same thing again\nwhoami         # show your user name\n")
        quiz = build_module_quiz("Linux", "Shell", [("Moving around", "", code, "bash")])
        assert_well_formed(self, quiz)
        self.assertNotIn("same thing", str(quiz))

    def test_a_lesson_without_content_still_gets_five_questions(self):
        assert_well_formed(self, build_module_quiz("Linux", "Empty lesson"))


class SeededQuizSampleTest(TestCase):
    """Two lessons (one hand written, one generated, where present) from every technology."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_tutorials", verbosity=0)

    def test_every_technology(self):
        sample = {}
        for tutorial in Tutorial.objects.filter(is_published=True).prefetch_related("sections").order_by("slug"):
            if any(s.quiz_json for s in tutorial.sections.all()):
                continue  # written quiz: nothing here is generated
            handwritten = any(s.heading == "Assessment" for s in tutorial.sections.all())
            sample.setdefault((tutorial.topic, handwritten), tutorial)
        # Most courses now ship written quizzes; this covers the technologies that still get a built one.
        self.assertGreater(len({topic for topic, _ in sample}), 10)
        generic = []
        for (topic, _), tutorial in sorted(sample.items()):
            with self.subTest(topic=topic, lesson=tutorial.slug):
                quiz = quiz_for_tutorial(tutorial)
                assert_well_formed(self, quiz)
                specific = sum(bool(re.match(r"(You hit|Which command|Walkthrough|Which of these|Which description)",
                                             q["question"])) for q in quiz["questions"])
                # A lesson that ships its own written quiz is served that, not the built one.
                if specific < 3 and not any(s.quiz_json for s in tutorial.sections.all()):
                    generic.append(tutorial.slug)
        # The simulation-engine introduction is prose about the app itself.
        self.assertLessEqual(len(generic), 1, generic)
