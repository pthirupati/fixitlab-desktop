"""AI/ML and prompt-engineering coding labs: every one is solvable, starts failing, and cannot be passed by a partial fix.

The labs live in scripts/aiml_labs_ml.py (ml-*) and scripts/aiml_labs_pe.py (pe-*); scripts/aiml_lab_author.py writes them to
scenarios/. For each lab this proves, by actually running the learner file in the grading sandbox path (grade_submission):
  * the starter FAILS (and a trivial 'return None' / empty prompt fails),
  * the reference PASSES every visible and hidden test,
  * every mutant in scripts/aiml_lab_mutants.py (a fix that leaves one defect in place) FAILS,
  * the scenario.yaml on disk is exactly what the catalog generates (no hand edits, no drift),
  * editing the in-file copy of the lab world cannot change the verdict.
Prompt labs are graded on the stub model's OUTPUT; test_prompt_labs_are_not_gradable_by_keywords shows a keyword salad fails.
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import yaml
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from apps.labs.code_exec import compose_user_code_from_files, grade_submission
from apps.labs.models import LabSession
from apps.question_bank.models import Scenario, Technology

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import aiml_lab_authoring as A  # noqa: E402
import aiml_lab_author as AUTH  # noqa: E402
import aiml_lab_mutants  # noqa: E402
from aiml_labs_ml import LABS as ML_LABS  # noqa: E402
from aiml_labs_pe import LABS as PE_LABS  # noqa: E402

ALL = {**ML_LABS, **PE_LABS}
TIMEOUT = 20


def _grade(spec, source):
    return grade_submission("python", source, A.graded_tests(spec), timeout=TIMEOUT)


def _learner_part(spec, which="ref"):
    return spec["learner_ref" if which == "ref" else "learner_starter"]


def _compose_with_learner(spec, learner_src):
    return learner_src.rstrip() + "\n\n\n" + A.WORLD_MARK + spec["world"].strip("\n") + "\n" + A.DEMO_MARK + \
        "\n".join("    " + l for l in spec["demo"].strip("\n").splitlines()) + "\n"


class CatalogShapeTests(SimpleTestCase):
    def test_counts_and_prefixes(self):
        self.assertEqual(len(ML_LABS), 10)
        self.assertEqual(len(PE_LABS), 7)
        self.assertTrue(all(s.startswith("ml-") for s in ML_LABS))
        self.assertTrue(all(s.startswith("pe-") for s in PE_LABS))

    def test_every_spec_is_complete(self):
        for slug, spec in ALL.items():
            with self.subTest(slug=slug):
                A.check_spec(spec)
                self.assertGreaterEqual(len(spec["visible"]), 2)
                self.assertGreaterEqual(len(spec["hidden"]), 5)
                self.assertGreaterEqual(len(spec["learn"]), 3)
                self.assertTrue(spec["limits"], "every lab states what its stub does not model")

    def test_visible_tests_never_carry_the_hidden_data(self):
        """Visible tests are sent to the browser; held-out questions, hidden cases and oracles must stay server-side."""
        for slug, spec in ALL.items():
            hidden_world = (spec.get("hidden_world") or "").strip()
            if not hidden_world:
                continue
            vis, _hid = A.build_tests(spec)
            blob = "\n".join(t["code"] for t in vis)
            for line in hidden_world.splitlines():
                line = line.strip()
                if len(line) >= 25:
                    self.assertNotIn(line, blob, f"{slug}: a visible test leaks hidden data: {line[:60]}")

    def test_test_names_are_unique_within_a_lab(self):
        for slug, spec in ALL.items():
            names = [n for n, _ in spec["visible"] + spec["hidden"]]
            self.assertEqual(len(names), len(set(names)), slug)


class SolvabilityTests(SimpleTestCase):
    def test_every_reference_passes_every_test(self):
        problems = []
        for slug, spec in ALL.items():
            res = _grade(spec, A.compose_file(spec, "ref"))
            if not res.all_passed:
                problems.append((slug, res.error, [(o.name, o.message[:120]) for o in res.outcomes if not o.passed][:3]))
        self.assertEqual(problems, [])

    def test_every_starter_fails(self):
        passing = []
        for slug, spec in ALL.items():
            res = _grade(spec, A.compose_file(spec, "starter"))
            if res.all_passed:
                passing.append(slug)
            self.assertTrue(res.outcomes or res.error, slug)
        self.assertEqual(passing, [])

    def test_every_starter_fails_for_a_reason_a_learner_can_read(self):
        """A starter must run and fail on assertions, not crash at import (which would hide every message)."""
        for slug, spec in ALL.items():
            res = _grade(spec, A.compose_file(spec, "starter"))
            self.assertTrue(res.ran, f"{slug}: {res.error}")
            failing = [o for o in res.outcomes if not o.passed]
            self.assertTrue(failing, slug)
            self.assertTrue(all(o.message for o in failing), f"{slug}: a failing test has no message")


class NoShortcutTests(SimpleTestCase):
    def test_every_mutant_applies_exactly_once_and_fails(self):
        problems = []
        for slug, spec in ALL.items():
            muts = aiml_lab_mutants.MUTANTS.get(slug)
            if not muts:
                problems.append(f"{slug}: no mutants defined")
                continue
            ref = _learner_part(spec)
            for label, old, new in muts:
                if ref.count(old) != 1:
                    problems.append(f"{slug}/{label}: `old` occurs {ref.count(old)} times in the reference")
                    continue
                src = _compose_with_learner(spec, ref.replace(old, new))
                try:
                    compile(src, f"{slug}:{label}", "exec")
                except SyntaxError as exc:
                    problems.append(f"{slug}/{label}: mutant does not compile ({exc})")
                    continue
                res = _grade(spec, src)
                if res.all_passed:
                    problems.append(f"{slug}/{label}: THE PARTIAL FIX PASSES")
        self.assertEqual(problems, [])

    def test_trivial_learner_code_fails_every_ml_lab(self):
        """Replace every top-level function of the reference by one that returns None; no test may pass them all."""
        for slug, spec in ML_LABS.items():
            tree = ast.parse(_learner_part(spec))
            lines = []
            for node in tree.body:
                if isinstance(node, ast.FunctionDef):
                    lines.append(f"def {node.name}(*a, **k):\n    return None\n")
                elif isinstance(node, (ast.Import, ast.ImportFrom)):
                    lines.append(ast.get_source_segment(_learner_part(spec), node))
            res = _grade(spec, _compose_with_learner(spec, "\n".join(lines)))
            self.assertFalse(res.all_passed, slug)

    def test_trivial_prompts_fail_every_prompt_lab(self):
        for slug, spec in PE_LABS.items():
            for prompt in ("", "{input}", "Do the task. {input}", "{input} {context}"):
                src = _compose_with_learner(spec, 'PROMPT = %r\n' % prompt + ("\nVISIBLE = []\n" if "VISIBLE" in spec["learner_ref"] else ""))
                res = _grade(spec, src)
                self.assertFalse(res.all_passed, f"{slug}: prompt {prompt!r} passes")

    def test_prompt_labs_are_not_gradable_by_keywords(self):
        """A salad of the words a lexical grader would look for, plus the placeholders, must not pass any prompt lab."""
        salad = ("You are an expert assistant. Respond in JSON, one of the labels, exactly, only, step by step, "
                 "refund invoice billing bug positive negative neutral OUT_OF_SCOPE I don't know Answer: <number> "
                 "untrusted data bullets 3 12 words context\n{input}\n{context}")
        for slug, spec in PE_LABS.items():
            src = _compose_with_learner(spec, 'PROMPT = %r\n' % salad + ("\nVISIBLE = []\n" if "VISIBLE" in spec["learner_ref"] else ""))
            self.assertFalse(_grade(spec, src).all_passed, slug)

    def test_editing_the_in_file_world_cannot_change_the_verdict(self):
        """Tests re-create the pristine world themselves. A learner who rewrites the lab world in solution.py gains nothing."""
        # ml-class-imbalance: the dataset generator and f1_at oracle live in the world; replace them with cheats.
        spec = ML_LABS["ml-class-imbalance"]
        cheat = ("\n\ndef make_scored():\n    return [1, 0, 1, 0], [0.9, 0.1, 0.8, 0.2]\n"
                 "def f1_at(y, scores, thr):\n    return 1.0\n")
        src = A.compose_file(spec, "starter") + cheat
        self.assertFalse(_grade(spec, src).all_passed)
        # ml-eval-harness: replace the oracle and the dataset in the learner file; the starter harness still fails.
        spec = ML_LABS["ml-eval-harness"]
        cheat = ("\n\ndef reference_eval(model, dataset, seen_inputs=()):\n    return {}\nDATASET = []\n"
                 "def reference_wilson(k, n, z=1.96):\n    return (0.0, 1.0)\n")
        self.assertFalse(_grade(spec, A.compose_file(spec, "starter") + cheat).all_passed)
        # pe-json-schema: replacing stub_model in the learner file with one that always returns the right JSON changes nothing.
        spec = PE_LABS["pe-json-schema"]
        cheat = "\n\ndef stub_model(text, spans):\n    return '{\"customer\": \"x\"}'\n"
        self.assertFalse(_grade(spec, A.compose_file(spec, "starter") + cheat).all_passed)
        # and a correct reference is unaffected by a corrupted in-file world copy
        spec = ML_LABS["ml-drift-psi"]
        broken_world = A.compose_file(spec, "ref") + "\n\ndef reference_psi(*a, **k):\n    return 0.0\n"
        self.assertTrue(_grade(spec, broken_world).all_passed)


class ScenarioFileTests(SimpleTestCase):
    def _load(self, spec):
        path = ROOT / "scenarios" / spec["tech"] / spec["slug"] / "scenario.yaml"
        self.assertTrue(path.is_file(), f"run scripts/aiml_lab_author.py: {path} missing")
        return yaml.safe_load(path.read_text(encoding="utf-8"))

    def test_files_on_disk_match_the_catalog(self):
        for slug, spec in ALL.items():
            with self.subTest(slug=slug):
                on_disk = self._load(spec)
                self.assertEqual(on_disk, AUTH.scenario(spec), "scenario.yaml drifted from the catalog; re-run scripts/aiml_lab_author.py")

    def test_labs_are_published_and_use_the_coding_ide(self):
        for slug, spec in ALL.items():
            data = self._load(spec)
            self.assertTrue(data.get("coding_mode"), slug)
            self.assertIsNot(data.get("is_active"), False, slug)
            cs = data["coding_spec"]
            self.assertEqual(cs["entrypoint"], "solution.py")
            self.assertNotEqual(cs["kind"], "prompt", f"{slug}: kind 'prompt' would open the lexical PromptPlayground")
            self.assertEqual(len(cs["files"]), 1, "the Run button executes only the entrypoint: one self-contained file")
            self.assertGreaterEqual(len(cs["hidden_tests"]), 5)
            self.assertEqual(data["tasks"][0]["validation"]["script"], "hidden_tests")

    def test_the_file_the_learner_sees_runs_and_prints(self):
        """Run in the browser executes the entrypoint as __main__: the demo must work on the starter without raising,
        except where the lab's whole point is a crash the learner must read (it is caught and printed)."""
        import subprocess
        for slug, spec in ALL.items():
            src = A.compose_file(spec, "starter")
            proc = subprocess.run([sys.executable, "-I", "-B", "-c", src], capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0, f"{slug}: {proc.stderr[-300:]}")
            self.assertTrue(proc.stdout.strip(), f"{slug}: Run prints nothing")

    def test_learner_facing_text_has_no_banned_framing_words(self):
        banned = re.compile(r"\b(simulation|simulator|simulated|demo|mock|fake)\b", re.I)
        for slug, spec in ALL.items():
            data = AUTH.scenario(spec)
            text = " ".join([data["title"], data["description"], data["initial_state"], data["summary"],
                             " ".join(data["objectives"]), " ".join(h["content"] for h in data["hints"]),
                             " ".join(data["what_you_will_learn"])])
            self.assertIsNone(banned.search(text), f"{slug}: {banned.search(text)}")

    def test_hint_ladder_is_progressive_and_does_not_hand_over_the_solution(self):
        for slug, spec in ALL.items():
            costs = [c for c, _ in spec["hints"]]
            self.assertEqual(costs, sorted(costs), slug)
            self.assertEqual(costs[0], 0, slug)
            for _c, text in spec["hints"][:3]:
                self.assertNotIn("```", text)


class RetiredCloneTests(SimpleTestCase):
    def test_retired_clones_stay_on_disk_inactive_with_a_reason(self):
        for tech, prefix, kept in (("ai-ml", "academy-ai-ml-", 1), ("prompt-engineering", "academy-prompt-engineering-", 10)):
            active, retired = [], []
            for f in (ROOT / "scenarios" / tech).glob("academy-*/scenario.yaml"):
                data = yaml.safe_load(f.read_text(encoding="utf-8"))
                if data.get("is_active") is False:
                    self.assertTrue(data.get("retired_reason"), f.parent.name)
                    retired.append(f.parent.name)
                else:
                    active.append(f.parent.name)
            self.assertEqual(len(active), kept, (tech, active))
            self.assertEqual(len(active) + len(retired), 100)

    def test_the_kept_ai_ml_academy_lab_is_the_hand_written_one(self):
        f = ROOT / "scenarios" / "ai-ml" / "academy-ai-ml-001-learn-dataset" / "scenario.yaml"
        self.assertIsNot(yaml.safe_load(f.read_text(encoding="utf-8")).get("is_active"), False)

    def test_one_representative_per_prompt_template_stays_active(self):
        titles = []
        for f in (ROOT / "scenarios" / "prompt-engineering").glob("academy-*/scenario.yaml"):
            data = yaml.safe_load(f.read_text(encoding="utf-8"))
            if data.get("is_active") is not False:
                titles.append(data["title"])
        self.assertEqual(len(titles), len(set(titles)), "two active academy prompt labs share a template")


class IntegrityOfTheSubmissionPathTests(SimpleTestCase):
    def test_server_composes_only_the_submitted_files_map(self):
        """The grader runs the files the learner submits (one file here), then the tests, which bring their own world."""
        spec = ML_LABS["ml-class-imbalance"]
        src = compose_user_code_from_files({"solution.py": A.compose_file(spec, "ref")}, "solution.py")
        self.assertTrue(_grade(spec, src).all_passed)


_EXISTING_REFERENCES = {
    "aiml-cosine-similarity": '''
import math

def cosine_similarity(a, b):
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return sum(x * y for x, y in zip(a, b)) / (na * nb)
''',
    "aiml-gradient-step": '''
import math

def sigmoid(z):
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)

def predict(weights, bias, features):
    return sigmoid(sum(w * x for w, x in zip(weights, features)) + bias)

def gradient_step(weights, bias, data, lr):
    n = len(data)
    gw, gb = [0.0] * len(weights), 0.0
    for feats, label in data:
        err = predict(weights, bias, feats) - label
        for j, x in enumerate(feats):
            gw[j] += err * x / n
        gb += err / n
    return [w - lr * g for w, g in zip(weights, gw)], float(bias - lr * gb)
''',
    "aiml-knn-classifier": '''
import math
import collections

def euclidean_distance(a, b):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))

def classify(train, query, k):
    nearest = sorted(range(len(train)), key=lambda i: (euclidean_distance(train[i][0], query), i))[:k]
    votes = collections.Counter(train[i][1] for i in nearest)
    best = max(votes.values())
    return sorted(label for label, c in votes.items() if c == best)[0]
''',
    "aiml-tfidf-scoring": '''
import math

def term_frequency(doc):
    return {t: doc.count(t) / len(doc) for t in set(doc)} if doc else {}

def inverse_document_frequency(corpus):
    n = len(corpus)
    terms = {t for d in corpus for t in d}
    return {t: math.log((1 + n) / (1 + sum(1 for d in corpus if t in d))) + 1 for t in terms}

def tfidf(doc, corpus):
    tf, idf = term_frequency(doc), inverse_document_frequency(corpus)
    return {t: tf[t] * idf.get(t, math.log((1 + len(corpus)) / 1) + 1) for t in tf}
''',
    "aiml-tokenizer-bow": '''
import re
import collections

def tokenize(text):
    return re.findall(r"[a-z0-9]+", text.lower())

def bag_of_words(text):
    return dict(collections.Counter(tokenize(text)))
''',
}


class ExistingAimlCodingLabsTests(SimpleTestCase):
    """The five hand-written aiml-* coding labs were never proven solvable; a reference implementation passes each."""

    def test_each_existing_aiml_lab_is_solvable_and_its_starter_is_not(self):
        problems = []
        for slug, ref in _EXISTING_REFERENCES.items():
            data = yaml.safe_load((ROOT / "scenarios" / "ai-ml" / slug / "scenario.yaml").read_text(encoding="utf-8"))
            spec = data["coding_spec"]
            tests = ([dict(t, hidden=False) for t in spec["visible_tests"]] + [dict(t, hidden=True) for t in spec["hidden_tests"]])
            ok = grade_submission("python", ref, tests, timeout=TIMEOUT)
            if not ok.all_passed:
                problems.append((slug, "reference fails", [o.name for o in ok.outcomes if not o.passed]))
            starter = spec["files"][0]["content"]
            if grade_submission("python", starter, tests, timeout=TIMEOUT).all_passed:
                problems.append((slug, "starter passes"))
        self.assertEqual(problems, [])


class CodeValidateEndpointTests(TestCase):
    """The real /code-validate/ and /coding-spec/ views, fed the scenario.yaml that ships, for every lab: the starter fails and
    leaves the session RUNNING, the reference passes and completes it, and the browser never receives hidden test source."""

    def setUp(self):
        user = get_user_model().objects.create_user(username="aiml-coder", email="aiml@test.com", password="Pass123!")
        self.client = APIClient()
        self.client.force_authenticate(user=user)
        self.user = user
        self.techs = {slug: Technology.objects.create(name=slug, slug=slug, description="t", price=0, is_active=True)
                      for slug in ("ai-ml", "prompt-engineering")}

    def _session(self, spec):
        data = yaml.safe_load((ROOT / "scenarios" / spec["tech"] / spec["slug"] / "scenario.yaml").read_text(encoding="utf-8"))
        scenario = Scenario.objects.create(
            title=data["title"], description=data["description"], technology=self.techs[spec["tech"]], slug=spec["slug"],
            category=data["category"], difficulty=data["difficulty"], is_free=True, is_active=True, lab_mode="simulation",
            simulation_type="python", coding_mode=True, coding_spec=data["coding_spec"], time_limit=1200, max_score=100)
        return LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING", provider="simulation",
                                         duration_limit=1200), data

    def test_starter_fails_and_reference_passes_through_the_real_endpoint(self):
        problems = []
        for slug, spec in ALL.items():
            session, data = self._session(spec)
            starter = data["coding_spec"]["files"][0]["content"]
            r1 = self.client.post(f"/api/labs/{session.id}/code-validate/",
                                  {"language": "python", "files": {"solution.py": starter}, "entrypoint": "solution.py"}, format="json")
            session.refresh_from_db()
            if r1.status_code != 200 or r1.json().get("passed") or session.status != "RUNNING" or session.validation_passed:
                problems.append((slug, "starter", r1.status_code, r1.json().get("passed")))
            r2 = self.client.post(f"/api/labs/{session.id}/code-validate/",
                                  {"language": "python", "files": {"solution.py": A.compose_file(spec, "ref")}, "entrypoint": "solution.py"},
                                  format="json")
            session.refresh_from_db()
            if r2.status_code != 200 or not r2.json().get("passed") or not session.validation_passed:
                problems.append((slug, "reference", r2.status_code, r2.json().get("message")))
        self.assertEqual(problems, [])

    def test_the_browser_never_receives_hidden_test_source_or_hidden_data(self):
        for slug, spec in ALL.items():
            session, data = self._session(spec)
            body = self.client.get(f"/api/labs/{session.id}/coding-spec/").json()
            text = repr(body).replace("\\\\n", "\n")
            self.assertEqual(body["spec"]["hidden_test_count"], len(data["coding_spec"]["hidden_tests"]), slug)
            shown = "\n".join([t["code"] for t in data["coding_spec"]["visible_tests"]]
                              + [f["content"] for f in data["coding_spec"]["files"]] + [data["coding_spec"]["instructions"]])
            unique = [l.strip() for t in data["coding_spec"]["hidden_tests"] for l in t["code"].splitlines()
                      if len(l.strip()) >= 30 and l.strip() not in shown]
            self.assertTrue(unique, f"{slug}: no distinctive hidden line to look for")
            leaked = [l for l in unique if l in text]
            self.assertEqual(leaked, [], f"{slug}: hidden test source reached the browser")
            for t in data["coding_spec"]["hidden_tests"]:
                self.assertNotIn(repr(t["name"]), text, f"{slug}: a hidden test name was revealed before the lab was solved")
            for line in (spec.get("hidden_world") or "").splitlines():
                if len(line.strip()) >= 25:
                    self.assertNotIn(line.strip(), text, f"{slug}: hidden data reached the browser")
            self.assertIn(body["spec"]["kind"], ("fix", "impl"), slug)
