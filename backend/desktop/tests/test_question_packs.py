"""Question banks: validation of imported files, practice and the skill map, erase, backup and interviews."""
import json
import shutil
import tempfile
from pathlib import Path

from django.test import SimpleTestCase, override_settings

from desktop import question_bank_builtin, question_packs as qp


def _pack(**over):
    return {"format": "fixitlab-question-pack", "version": 1, "id": "mine", "title": "Mine",
            "choice_questions": [{"id": "a", "objective": "o1", "question": "Q?", "options": ["x", "y"], "answer": [1]}],
            "case_questions": [{"id": "b", "objective": "o2", "question": "Port?", "accept": ["22"]}],
            "interview_questions": [{"question": "What is a runqueue?", "technology": "Linux"}], **over}


class PackTests(SimpleTestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        override = override_settings(DATA_DIR=Path(self.dir))
        override.enable()
        self.addCleanup(override.disable)

    def test_built_in_banks_are_valid_and_cover_objectives_of_every_track(self):
        packs = question_bank_builtin.packs()
        self.assertEqual(len(packs), 14)
        tracks = Path(question_bank_builtin.__file__).parents[1] / "apps/certifications/management/commands/data"
        written = " ".join(p.read_text() for p in tracks.glob("*.yaml"))
        for pack in packs:
            clean = qp.validate(pack)
            self.assertIn(pack["certification"], written)
            for question in clean["choice_questions"]:
                self.assertIn(question["objective"], written)

    def test_bad_files_are_refused_and_nothing_is_written(self):
        bad = [
            "not json", "[]", json.dumps(_pack(format="other")), json.dumps(_pack(version=2)),
            json.dumps(_pack(id="../escape")), json.dumps(_pack(title="")),
            json.dumps(_pack(choice_questions=[{"question": "Q", "options": ["x"], "answer": [0]}])),
            json.dumps(_pack(choice_questions=[{"question": "Q", "options": ["x", "y"], "answer": [True]}])),
            json.dumps(_pack(case_questions=[{"question": "Q", "accept": []}])),
            json.dumps(_pack(interview_questions=[{"question": "Q", "level": 9}])),
            "[" * 100000, json.dumps(_pack(description="x" * qp.MAX_BYTES)),
        ]
        for text in bad:
            with self.assertRaises(qp.PackError, msg=text[:60]):
                qp.save(qp.parse(text), replace=True)
        self.assertEqual(list(Path(self.dir).rglob("*.json")), [])

    def test_save_does_not_overwrite_without_replace_and_drops_unknown_fields(self):
        saved = qp.save(_pack(script="rm -rf /"), replace=False)
        self.assertNotIn("script", saved)
        with self.assertRaises(qp.PackError):
            qp.save(_pack(), replace=False)
        with self.assertRaises(qp.PackError):
            qp.save(_pack(id="builtin-cka"), replace=True)
        self.assertEqual(qp.save(_pack(title="Again"), replace=True)["title"], "Again")

    def test_quiz_hides_answers_and_grading_builds_the_skill_map(self):
        qp.save(_pack(), replace=False)
        self.assertNotIn("answer", json.dumps(qp.quiz("mine")))
        self.assertNotIn("accept", json.dumps(qp.quiz("mine")))
        result = qp.grade("mine", [{"kind": "choice", "id": "a", "answer": [1]}, {"kind": "case", "id": "b", "answer": " 23 "}])
        self.assertEqual((result["correct"], result["total"]), (1, 2))
        self.assertEqual([(r["objective"], r["correct"]) for r in qp.skill_map("mine")], [("o1", 1), ("o2", 0)])
        qp.grade("mine", [{"kind": "case", "id": "b", "answer": "22."}])
        self.assertEqual(qp.skill_map("mine")[1]["correct"], 1)
        self.assertEqual(len(qp.own_packs()), 1)  # the results file is not read as a pack
        self.assertTrue(qp.delete("mine"))
        self.assertEqual(qp._results(), {})

    def test_backup_round_trip(self):
        qp.save(_pack(), replace=False)
        qp.grade("mine", [{"kind": "choice", "id": "a", "answer": [1]}])
        saved = json.loads(json.dumps(qp.export_all()))
        shutil.rmtree(Path(self.dir) / "question_packs")
        self.assertEqual(qp.restore_all(saved), 1)
        self.assertEqual(qp.skill_map("mine")[0]["correct"], 1)

    def test_own_questions_are_asked_in_interviews_on_desktop(self):
        from apps.interviews.services.dialogue import brain

        qp.save(_pack(), replace=False)
        args = {"lang": "en", "round_type": "technical", "level": 2, "tech_names": ["Linux"], "seed": "s", "exclude": set()}
        with self.settings(DESKTOP_MODE=True):
            pool = brain.build_pool(**args)
            self.assertEqual(pool[0]["q"], "What is a runqueue?")
        with self.settings(DESKTOP_MODE=False):
            self.assertNotEqual(brain.build_pool(**args)[0]["q"], "What is a runqueue?")
