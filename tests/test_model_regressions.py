import json
from pathlib import Path
import unittest

from evaluate_extraction import checks_for
from extraction_structuree import build_project
from serveur import check_project


ROOT = Path(__file__).parent


class ModelRegressionTest(unittest.TestCase):
    def test_s28_audio_replay_keeps_quantities_and_transfer_destinations(self):
        fixture = json.loads((ROOT / 's28_audio_regression.json').read_text(encoding='utf-8'))
        project, notes, grounded = build_project(fixture['transcript'], fixture['facts'])
        check_project(project, approved=True)
        failures = [c for c in checks_for(fixture['case'], project, notes) if not c['passed']]
        self.assertEqual([(c['field'], c['actual']) for c in failures], [('client', 'Meka Atlas')])
        self.assertEqual(len(project['etapes']), 3)
        from verification_vsm import build_review
        review = build_review(project, grounded, fixture['transcript']['speaker_segments'], notes)
        self.assertFalse(any(i['kind'] == 'conflict' for i in review['issues']))
        self.assertTrue(all(entry['sources'] for entry in review['evidence']))

    def test_l27_real_audio(self):
        fixture = json.loads((ROOT / "l27_audio_regression.json").read_text(encoding="utf-8"))
        project, notes, grounded = build_project(fixture["transcript"], fixture["facts"])
        check_project(project, approved=True)
        failures = [c for c in checks_for(fixture["case"], project, notes) if not c["passed"]]
        self.assertEqual([(c["field"], c["actual"]) for c in failures], [("fournisseur", "Electro-Nord")])
        self.assertTrue(any(f["value"] == 140 and f["status"] == "hors_perimetre" for f in grounded if f["champ"] == "cycle_s"))

    def test_real_audio_transcript(self):
        fixture = json.loads((ROOT / "k42_audio_regression.json").read_text(encoding="utf-8"))
        for transcript, facts in (("transcript", "facts"), ("fp32_transcript", "fp32_facts")):
            with self.subTest(source=transcript):
                p, notes, _ = build_project(fixture[transcript], fixture[facts])
                check_project(p, approved=True)
                self.assertEqual([c for c in checks_for(fixture["case"], p, notes) if not c["passed"]], [])

    def test_k42_original_script(self):
        fixture = json.loads((ROOT / "k42_regression.json").read_text(encoding="utf-8"))
        case = fixture["case"]
        for key in ("facts", "fresh_facts"):
            with self.subTest(responses=key):
                project, notes, _ = build_project({"segments": [{"text": text} for text in case["segments"]]}, fixture[key])
                check_project(project, approved=True)
                self.assertEqual([c for c in checks_for(case, project, notes) if not c["passed"]], [])

    def test_recorded_model_responses_against_annotated_meetings(self):
        fixtures = json.loads((ROOT / "model_responses.json").read_text(encoding="utf-8"))
        cases = [case for name in ("scenario_development", "scenario_validation", "scenario_holdout", "stress_meeting")
                 for case in json.loads((ROOT / (name + ".json")).read_text(encoding="utf-8"))]
        self.assertEqual(set(fixtures), {case["name"] for case in cases})
        for case in cases:
            with self.subTest(meeting=case["name"]):
                transcript = {"segments": [{"text": text, "start": i*10} for i, text in enumerate(case["segments"])]}
                project, notes, _ = build_project(transcript, fixtures[case["name"]])
                check_project(project, approved=bool(project["etapes"]))
                failures = [c for c in checks_for(case, project, notes) if not c["passed"]]
                self.assertEqual(failures, [])
