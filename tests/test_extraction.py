import unittest
from unittest.mock import patch

from extraction_vsm import extract
from serveur import check_project


def draft(*phrases, model=""):
    rows = [{"text": phrase, "start": i, "end": i + 0.8} for i, phrase in enumerate(phrases)]
    return extract({"segments": rows}, model=model)


class ExtractionTest(unittest.TestCase):
    def test_fragmented_measurements_survive_speaker_attribution(self):
        fragments = [
            ("Les étapes. Découpe puis montage.", "A"),
            ("Découpe. Cycle.", "B"), ("90", None), ("secondes.", "B"),
            ("Le montage prend", "A"), ("3", "A"), ("minutes par pièce.", "A"),
            ("Attente avant le montage.", "B"), ("25 minutes.", "B"),
            ("Stock avant le montage.", "A"), ("12", "A"), ("kits.", "A"),
        ]
        rows = [{"text": text, "speaker": speaker, "start": i, "end": i + 0.8,
                 "uncertain": i in {2, 3, 5, 8, 10}} for i, (text, speaker) in enumerate(fragments)]
        project, notes = extract({"speaker_segments": rows}, model="")
        self.assertEqual([s["nom"] for s in project["etapes"]], ["Découpe", "Montage"])
        a, b = project["etapes"]
        self.assertEqual((a["cycle_s"], b["cycle_s"], b["attente_avant_min"], b["stock_avant"]), (90, 180, 25, 12))
        self.assertTrue(any("[2 s] (incertain) 90" in note for note in notes))
        check_project(project, approved=True)

    def test_local_corrections_confirmations_and_non_current_values(self):
        project, notes = draft("Montage : cycle 4 minutes.", "Non, je corrige : 3 minutes.",
                               "Montage : cycle 3 minutes.", "Objectif. Montage : cycle 2 minutes.",
                               "Montage : cycle 7 minutes par lot.", "Montage : cycle 6 minutes ?",
                               "Hier, le montage prend 8 minutes par pièce.")
        self.assertEqual([(s["nom"], s["cycle_s"]) for s in project["etapes"]], [("Montage", 180)])
        for reason in ("Correction", "Objectif", "lot", "Question", "historique"):
            self.assertTrue(any(reason in note for note in notes), reason)

    def test_unresolved_conflict_and_repetition(self):
        project, notes = draft("Montage : cycle 4 minutes.", "Montage : cycle 5 minutes.",
                               "Montage : cycle 4 minutes.")
        self.assertIsNone(project["etapes"][0]["cycle_s"])
        self.assertTrue(any("contradictoires" in note for note in notes))

    def test_correction_does_not_cross_an_unrelated_turn(self):
        project, _ = draft("Montage : cycle 4 minutes.", "Et pour la livraison ?", "Je corrige : 3 minutes.")
        self.assertEqual(project["etapes"][0]["cycle_s"], 240)

    def test_empty_model_response_uses_local_evidence(self):
        with patch("extraction_vsm.ollama_claims", return_value=[]):
            project, _ = draft("Montage : cycle 4 minutes.", model="test")
        self.assertEqual(project["etapes"][0]["cycle_s"], 240)

    def test_model_cannot_recombine_numbers_and_units_or_publish_a_target(self):
        facts = [{"phrase": phrase, "sources": [i], "statut": "actuel"} for i, phrase in [
            (1, "Étapes : Montage"), (2, "Montage : cycle 4 minutes"), (3, "Montage : valeur ajoutée 2 minutes")]]
        with patch("extraction_vsm.ollama_claims", return_value=facts):
            project, notes = draft("Étapes : Montage.", "4 secondes puis 9 minutes.",
                                   "Objectif : 2 minutes.", model="test")
        self.assertIsNone(project["etapes"][0]["cycle_s"])
        self.assertIsNone(project["etapes"][0]["va_s"])
        self.assertTrue(any("[1 s]" in note for note in notes))
        self.assertTrue(any("[2 s]" in note for note in notes))
