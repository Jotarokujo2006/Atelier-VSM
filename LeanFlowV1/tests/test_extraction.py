import unittest
from unittest.mock import patch

import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "atelier.settings")
django.setup()

from cartographie.traitement import verifier_projet  # noqa: E402
from extraction_vsm import contextual_segments, extract  # noqa: E402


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
        verifier_projet(project, True)

    def test_sentence_end_given_to_another_speaker_stays_with_its_sentence(self):
        rows = [{"text": "Chaque pièce nécessite 5 minutes de", "speaker": "SPEAKER_01", "start": 8, "end": 9.9},
                {"text": "traitement.", "speaker": None, "uncertain": True, "start": 10, "end": 10.5},
                {"text": "Après la découpe, transport.", "speaker": "SPEAKER_00", "start": 11, "end": 13}]
        self.assertEqual([texte for texte, _ in contextual_segments(rows)],
                         ["Chaque pièce nécessite 5 minutes de traitement.", "la découpe, transport."])

    def test_free_narrative_meeting(self):
        textes = ["La première opération est la découpe des pièces métalliques, chaque pièce nécessite cinq minutes de traitement.",
                  "Après la découpe, les pièces sont transportées vers l'atelier de assemblage, nous avons un stock de 12 pièces, "
                  "on attend avec un délai moyen de deux heures.",
                  "Pour résumer, nous avons trois étapes principales, la découpe, le transport et l'assemblage.",
                  "Notre objectif sera de réduire le temps d'attente de deux heures."]
        rows = [{"text": t, "speaker": "A", "start": i * 10, "end": i * 10 + 8} for i, t in enumerate(textes)]
        project, _ = extract({"speaker_segments": rows}, model="")
        decoupe, transport, assemblage = project["etapes"]
        self.assertEqual((decoupe["nom"], decoupe["cycle_s"], transport["nom"]), ("Découpe", 300, "Transport"))
        self.assertEqual((assemblage["nom"], assemblage["stock_avant"], assemblage["attente_avant_min"]), ("Assemblage", 12, 120))

    def test_natural_dictation_with_ordinals_and_split_numbers(self):
        fragments = ["Le client demande", "480", "pièces par jour. Première étape, découpe cycle", "2",
                     "minutes, changement de série", "10", "minutes. Un opérateur", "stocke avant sur soudure", "200",
                     "pièces. Deuxième étape, soudure, cycle", "5 minutes,", "deux opérateurs. Non, je corrige, soudure,",
                     "cycle", "3", "minutes. Stocke avant assemblage,", "150", "pièces. Troisième étape, assemblage, cycle",
                     "4", "minutes. Quatrième étape, contrôle final. Cycle", "1", "minute, un opérateur. L'an prochain, nous voulons passer l'assemblage à", "2", "minutes."]
        rows = [{"text": text, "speaker": "A", "start": i, "end": i + 0.8} for i, text in enumerate(fragments)]
        project, notes = extract({"speaker_segments": rows}, model="")
        self.assertEqual(project["demande_par_jour"], 480)
        self.assertEqual([(s["nom"], s["cycle_s"], s["stock_avant"]) for s in project["etapes"]],
                         [("Découpe", 120, None), ("Soudure", 180, 200), ("Assemblage", 240, 150), ("Contrôle final", 60, None)])
        self.assertTrue(any("Correction" in note for note in notes))

    def test_reference_script_with_colons(self):
        project, notes = draft(
            "Le client demande 480 pièces par jour.",
            "Première étape, Découpe : cycle 2 minutes, changement de série 10 minutes, un opérateur.",
            "Stock avant Soudure : 200 pièces.", "Deuxième étape, Soudure : cycle 5 minutes, deux opérateurs.",
            "Non, je corrige : Soudure : cycle 3 minutes.", "Stock avant Assemblage : 150 pièces.",
            "Troisième étape, Assemblage : cycle 4 minutes, deux opérateurs.",
            "Est-ce que le contrôle final prend bien 1 minute ?",
            "Quatrième étape, Contrôle final : cycle 1 minute, un opérateur.",
            "L'an prochain, nous voulons passer l'assemblage à 2 minutes.")
        self.assertEqual(project["demande_par_jour"], 480)
        self.assertEqual([(s["nom"], s["cycle_s"], s["stock_avant"]) for s in project["etapes"]],
                         [("Découpe", 120, None), ("Soudure", 180, 200), ("Assemblage", 240, 150), ("Contrôle final", 60, None)])
        self.assertTrue(any("Question" in note for note in notes))

    def test_whisper_commas_replace_the_guide_colons(self):
        project, _ = draft("Fournisseurs, Magasin.", "Client, Service irrigation.", "Étape, préparation du kit, puis assemblage.",
                           "Demande client, 80 pompes par jour.", "Temps net disponibles, 420 minutes par jour.",
                           "Préparation du kit, valeur ajoutée 90 secondes.", "Attente avant assemblage, 45 minutes.")
        self.assertEqual((project["fournisseur"], project["client"]), ("Magasin", "Service irrigation"))
        self.assertEqual((project["demande_par_jour"], project["minutes_disponibles_par_jour"]), (80, 420))
        kit, assemblage = project["etapes"]
        self.assertEqual((kit["nom"], kit["va_s"], assemblage["attente_avant_min"]), ("Préparation du kit", 90, 45))

    def test_free_speech_openers_and_spoken_durations(self):
        project, _ = draft("Le client nous demande 120 cadres par jour.",
                           "On commence par le sciage, euh, le cycle c'est 90 secondes.",
                           "Ensuite il y a le pliage, cycle 2 minutes.", "Avant le pliage on a un stock de 40 tubes.",
                           "Puis le soudage, ça prend 4 minutes par cadre.", "Et enfin le contrôle, cycle 1 minute 30.",
                           "Dernière étape, l'emballage, cycle 2 minutes et demie.",
                           "Il y a 500 pièces en stock avant l'emballage.", "On a 7 heures de temps disponible par jour.",
                           "Le temps de cycle 4 minutes.")
        self.assertEqual((project["demande_par_jour"], project["minutes_disponibles_par_jour"]), (120, 420))
        self.assertEqual([(s["nom"], s["cycle_s"], s["stock_avant"]) for s in project["etapes"]],
                         [("Sciage", 90, None), ("Pliage", 120, 40), ("Soudage", 240, None),
                          ("Contrôle", 90, None), ("Emballage", 150, 500)])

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

    def test_model_omissions_are_filled_from_explicit_vsm_facts(self):
        facts = [{"phrase": "Étapes : Découpe puis emballage", "sources": [10], "statut": "actuel"}]
        with patch("extraction_vsm.ollama_claims", return_value=facts):
            project, _ = draft(
                "Fournisseurs, Magasin.", "Client, Service irrigation.", "Pilotage, Atelier.",
                "Demande client, 80 pompes par jour.", "Temps net disponibles, 420 minutes par jour.",
                "Flux : client -> pilotage : Commande hebdomadaire.",
                "Stock avant livraison, 25 pièces.", "Attente avant livraison, 30 minutes.",
                "Livraison : transfert Tiré.", "Étapes : Découpe puis emballage.",
                "Découpe : cycle 4 minutes.", "Découpe : valeur ajoutée 3 minutes.",
                "Découpe : responsable Opérateur.", "Découpe : transfert Poussé.", model="test")
        self.assertEqual(project["fournisseur"], "Magasin")
        self.assertEqual((project["client"], project["pilotage"]), ("Service irrigation", "Atelier"))
        self.assertEqual((project["demande_par_jour"], project["minutes_disponibles_par_jour"]), (80, 420))
        self.assertEqual(project["flux_information"], [{"de": "client", "vers": "pilotage", "libelle": "Commande hebdomadaire"}])
        self.assertEqual([step["nom"] for step in project["etapes"]], ["Découpe", "Emballage"])
        self.assertEqual((project["etapes"][0]["cycle_s"], project["etapes"][0]["va_s"],
                          project["etapes"][0]["acteur"], project["etapes"][0]["transfert"]),
                         (240, 180, "Opérateur", "Poussé"))
        self.assertEqual((project["sortie"]["stock"], project["sortie"]["attente_min"],
                          project["sortie"]["transfert"]), (25, 30, "Tiré"))

    def test_spoken_company_names_fill_supplier_client_and_planning(self):
        rows = [
            "Nous cantonnerons aujourd'hui le flux de la ligne de fabrication pour le client Inotech, le fournisseur principal des Métallex.",
            "Le client envoie une prévision à la planification chaque semaine.",
            "Étapes : Réception puis Découpe.",
        ]
        facts = [{"phrase": "Étapes : Réception puis Découpe", "sources": [3], "statut": "actuel"}]
        with patch("extraction_vsm.ollama_claims", return_value=facts):
            project, _ = draft(*rows, model="test")
        self.assertEqual((project["fournisseur"], project["client"], project["pilotage"]),
                         ("Métallex", "Inotech", "Planification"))

    def test_model_historical_fact_is_not_reintroduced_by_local_rules(self):
        facts = [{"phrase": "Montage : cycle 4 minutes", "sources": [1], "statut": "historique"}]
        with patch("extraction_vsm.ollama_claims", return_value=facts):
            project, _ = draft("Montage : cycle 4 minutes.", model="test")
        self.assertEqual(project["etapes"], [])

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
