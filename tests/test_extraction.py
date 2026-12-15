import unittest
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
import io
import os

from extraction_vsm import extract_legacy as extract, transcript_chunks, ollama_claims, ground_fact
from convertir_transcription import review_only
from serveur import check_project


def draft(*phrases, model=""):
    rows = [{"text": phrase, "start": i, "end": i + 0.8} for i, phrase in enumerate(phrases)]
    return extract({"segments": rows}, model=model)


class ExtractionTest(unittest.TestCase):
    def test_real_fragmented_meeting_restores_all_measurements(self):
        case = json.loads(Path(__file__).with_name("fragmented_meeting.json").read_text(encoding="utf-8"))
        with patch("extraction_vsm.ollama_claims", return_value=case["facts"]):
            project, notes = extract(case["transcript"], model="test")
        self.assertEqual((project["demande_par_jour"], project["minutes_disponibles_par_jour"]), (400, 420))
        expected = [(45, 200, 60), (75, 120, 30), (60, 40, 20), (30, 20, 10)]
        self.assertEqual([(s["cycle_s"], s["stock_avant"], s["attente_avant_min"]) for s in project["etapes"]], expected)
        self.assertEqual(project["sortie"]["stock"], 50)
        self.assertEqual(project["sortie"]["attente_min"], 120)
        self.assertTrue(all(s["va_s"] is None for s in project["etapes"]))
        self.assertEqual(project["fournisseur"], "métal nord")
        self.assertEqual(project["client"], "atlas équipement")
        self.assertFalse(project["flux_information"])
        self.assertTrue(any("Fréquence" in n for n in notes))

    def test_quote_matches_punctuation_and_number_spelling_without_fuzzy_matching(self):
        rows = [{"text": "Au montage : quatre minutes par pièce."}]
        fact = {"phrase": "Montage : cycle 4 minutes", "sources": [1], "evidence": "Au montage, 4 minutes par pièce."}
        self.assertIsNotNone(ground_fact(fact, rows))
        self.assertIsNone(ground_fact(dict(fact, evidence="Au montage, 5 minutes par pièce."), rows))

    def test_citation_repair_is_limited_to_neighboring_fragments(self):
        rows = [{"text": "Bonjour."}] * 5 + [{"text": "Montage : cycle 4 minutes."}]
        fact = {"sources": [1], "evidence": "Montage : cycle 4 minutes."}
        self.assertIsNone(ground_fact(fact, rows))

    def test_clear_grounded_fact_needs_only_one_model_call(self):
        fact = {"phrase": "Montage : cycle 4 minutes", "sources": [1], "statut": "actuel",
                "evidence": "Montage : cycle 4 minutes."}
        with patch("extraction_vsm.ollama_claims", return_value=[fact]) as model:
            project, _ = draft("Montage : cycle 4 minutes.", model="test")
        self.assertEqual(model.call_count, 1)
        self.assertEqual(project["etapes"][0]["cycle_s"], 240)

    def test_repeated_request_uses_cached_model_response(self):
        facts = [{"phrase": "Montage : cycle 4 minutes", "sources": [1], "statut": "actuel"}]
        response = json.dumps({"message": {"content": json.dumps({"faits": facts})}})
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"VSM_LLM_CACHE": directory}):
            with patch("extraction_vsm.build_opener") as opener:
                opener.return_value.open.return_value.__enter__.return_value = io.StringIO(response)
                rows = [{"text": "Montage : cycle 4 minutes."}]
                self.assertEqual(ollama_claims(rows, "test"), facts)
                self.assertEqual(ollama_claims(rows, "test"), facts)
                self.assertEqual(opener.return_value.open.call_count, 1)

    def test_between_processes_is_not_a_numeric_range(self):
        self.assertIsNone(review_only("Entre la découpe et l'emballage, les pièces attendent quinze minutes."))
        self.assertIsNotNone(review_only("Le cycle prend entre trois et quatre minutes."))

    def test_spoken_compound_french_numbers_match_model_digits(self):
        facts = [{"phrase": "Stock avant Montage : 80 pièces", "sources": [1], "statut": "actuel"},
                 {"phrase": "Montage : cycle 25 secondes", "sources": [2], "statut": "actuel"}]
        with patch("extraction_vsm.ollama_claims", return_value=facts):
            project, _ = draft("Stock avant Montage : quatre-vingts pièces.", "Montage : cycle vingt-cinq secondes.", model="test")
        self.assertEqual(project["etapes"][0]["stock_avant"], 80)
        self.assertEqual(project["etapes"][0]["cycle_s"], 25)

    def test_inverted_correction_status_cannot_keep_the_old_value(self):
        facts = [
            {"phrase": "Montage : cycle 4 minutes", "sources": [1], "statut": "actuel"},
            {"phrase": "Montage : cycle 3 minutes", "sources": [2], "statut": "obsolete"}]
        with patch("extraction_vsm.ollama_claims", return_value=facts):
            project, notes = draft("Montage : cycle 4 minutes.", "Je corrige : au montage, 3 minutes.", model="test")
        self.assertIsNone(project["etapes"][0]["cycle_s"])
        self.assertTrue(any("concurrentes" in n for n in notes))

    def test_a_fabricated_quote_is_rejected(self):
        fact = {"phrase": "Montage : cycle 4 minutes", "sources": [1], "statut": "actuel", "evidence": "Un autre passage."}
        with patch("extraction_vsm.ollama_claims", return_value=[fact]):
            project, notes = draft("Montage : cycle 4 minutes.", model="test")
        self.assertEqual(project["etapes"], [])
        self.assertTrue(any("Citation" in n for n in notes))

    def test_long_transcript_keeps_global_evidence_ids(self):
        rows = [{"text": "Discussion sans mesure. " * 100, "start": i, "end": i + .8} for i in range(8)]
        rows.append({"text": "Montage : cycle 4 minutes.", "start": 8, "end": 9})
        def response(chunk, model, audit=None):
            return [{"phrase": "Montage : cycle 4 minutes", "sources": [i], "statut": "actuel"}
                    for i, row in enumerate(chunk, 1) if "cycle" in row["text"]]
        with patch("extraction_vsm.ollama_claims", side_effect=response) as mock:
            project, notes = extract({"segments": rows}, model="test")
        self.assertEqual(project["etapes"][0]["cycle_s"], 240)
        self.assertGreater(mock.call_count, 2)
        self.assertTrue(any("[8 s]" in note for note in notes))

    def test_chunks_are_bounded_and_cover_every_row(self):
        rows = [{"text": "x" * 1300} for _ in range(10)]
        chunks = list(transcript_chunks(rows))
        self.assertTrue(all(sum(len(r["text"]) for r in c) <= 6000 for c in chunks))
        self.assertEqual({id(r) for c in chunks for r in c}, {id(r) for r in rows})

    def test_invalid_model_source_is_visible(self):
        with patch("extraction_vsm.ollama_claims", return_value=[
                {"phrase": "Montage : cycle 4 minutes", "sources": [999], "statut": "actuel"}]):
            _, notes = draft("Montage : cycle 4 minutes.", model="test")
        self.assertTrue(any("ValueError" in n for n in notes))

    def test_cross_block_conflict_has_a_separate_reconciliation(self):
        from extraction_vsm import reconcile_facts
        rows = [{"text": "Montage : cycle 4 minutes."}, {"text": "Je corrige : 3 minutes au montage."}]
        facts = [{"phrase": f"Montage : cycle {number} minutes", "sources": [i], "statut": "actuel"}
                 for i, number in [(1, 4), (2, 3)]]
        corrected = [dict(facts[0], statut="corrige"), facts[1]]
        report = {}
        with patch("extraction_vsm.ollama_claims", return_value=corrected):
            result = reconcile_facts(facts, rows, "test", report)
        self.assertEqual(result[0]["statut"], "corrige")
        self.assertEqual(result[1]["sources"], [2])
        self.assertEqual(len(report["reconciliations"]), 1)

    def test_diagnostics_preserve_failure_and_source_passes(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "extraction.json"
            with patch("extraction_vsm.ollama_claims", side_effect=OSError("Service absent")):
                extract({"segments": [{"text": "Montage : cycle 4 minutes.", "start": 0}]}, model="test", diagnostics=target)
            report = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(report["mode"], "rules_fallback")
        self.assertIn("Service absent", report["error"])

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
