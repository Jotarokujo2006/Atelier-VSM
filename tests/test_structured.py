import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from extraction_structuree import build_project
from nombres_fr import number, durations


def fact(field, value, evidence, step="Montage", unit="secondes", status="actuel", **extra):
    return dict(champ=field, valeur=value, preuve=evidence, etape=step, unite=unit,
                statut=status, sources=[1], **extra)


def build(text, *facts):
    return build_project({"segments": [{"text": text, "start": 0}]}, list(facts))


class NumbersTest(unittest.TestCase):
    def test_spoken_minutes_with_implicit_seconds(self):
        for text in ("une minute quinze par pièce", "1 minute 15 dont 50 secondes de valeur ajoutée", "deux minutes trente."):
            expected = 150 if text.startswith("deux") else 75
            self.assertIn(expected, [value for _, _, value in durations(text)])
        self.assertNotIn(75, [value for _, _, value in durations("une minute, quinze pièces en stock")])

    def test_composed_numbers(self):
        for text, expected in [("trois cents", 300), ("quatre cent vingt", 420),
                               ("cent quatre-vingts", 180), ("deux mille trois cent vingt et un", 2321),
                               ("quatre-vingt-dix-sept", 97), ("zéro", 0), ("un virgule cinq", 1.5),
                               ("un virgule vingt-cinq", 1.25), ("zéro virgule zéro cinq", 0.05)]:
            with self.subTest(text=text):
                self.assertEqual(number(text), expected)

    def test_combined_durations(self):
        for text, expected in [("une minute et quinze secondes", 75), ("une heure et demie", 5400),
                               ("un quart d'heure", 900), ("trois quarts d'heure", 2700)]:
            with self.subTest(text=text):
                self.assertIn(expected, [s for _, _, s in durations(text)])

    def test_unrelated_measurements_are_not_added(self):
        self.assertNotIn(300, [s for _, _, s in durations("60 secondes, puis 4 minutes")])
        self.assertNotIn(70, [s for _, _, s in durations("Sur ces quarante secondes, trente secondes correspondent à de la valeur ajoutée.")])


class StructuredTest(unittest.TestCase):
    def test_waiting_time_is_distinct_from_correction_and_dispatch(self):
        lines = ["Le processus comprend deux étapes dans l'ordre suivant, la découpe et le montage.",
                 "La découpe est assurée par Nora avec un cycle de 30 secondes.",
                 "Entre la découpe et le montage, les pièces attendent 12 minutes.",
                 "Le transfert suit le principe FIFO.",
                 "Pour le montage c'est Omar qui s'en occupe.",
                 "Attends je corrige, le temps de cycle du montage est de 42 secondes.",
                 "Elles attendent 15 minutes avant leur expédition."]
        order = fact("ordre", "", lines[0], step="", unit="", etapes=["découpe", "montage"])
        project, _, grounded = build_project({"segments": [{"text": s} for s in lines]}, [order])
        first, second = project["etapes"]
        self.assertEqual([first["acteur"], second["acteur"]], ["Nora", "Omar"])
        self.assertEqual(second["cycle_s"], 42)
        self.assertEqual(second["attente_avant_min"], 12)
        self.assertEqual(second["transfert"], "FIFO")
        self.assertEqual(project["sortie"]["attente_min"], 15)
        self.assertTrue(any(f["champ"] == "transfert" and f["sources"] == [3,4] for f in grounded))

    def test_explicit_absence_of_inventory_and_wait(self):
        text = "Les pièces arrivent au montage sans stock intermédiaire et sans attente."
        p, _, _ = build(text, fact("ordre", "", text, step="", unit="", etapes=["Montage"]))
        self.assertEqual(p["etapes"][0]["stock_avant"], 0)
        self.assertEqual(p["etapes"][0]["attente_avant_min"], 0)

    def test_demand_article_does_not_create_a_conflicting_quantity(self):
        text = "Le parcours normal est préparation puis montage. On a une demande de 160 pièces par jour."
        p, _, _ = build(text, fact('demande_par_jour', 160, 'On a une demande de 160 pièces par jour.', step='', unit='pièces par jour'))
        self.assertEqual(p['demande_par_jour'], 160)
        p, _, _ = build("Le parcours normal est préparation puis montage. La demande est une pièce par jour.")
        self.assertEqual(p['demande_par_jour'], 1)

    def test_information_relative_clause_without_comma(self):
        text = "Le parcours normal est préparation puis montage. Le client est Azur. Le service ordonnancement pilote la production. Azur envoie une commande quotidienne à l'ordonnancement qui transmet un programme quotidien au poste préparation."
        p, _, _ = build(text, fact('client', 'Azur', 'Le client est Azur.', step='', unit=''))
        self.assertEqual([(f['de'], f['vers']) for f in p['flux_information']], [('client', 'pilotage'), ('pilotage', 'etape-1')])

    def test_other_product_in_same_paragraph_does_not_hide_current_measure(self):
        rows = [
            {"text": "On décrit la fabrication des boitiers B16. Le parcours normal est moulage puis contrôle."},
            {"text": "Au contrôle le cycle est 18 secondes par boitier. Pour les produits B17, le moulage dure 160 secondes."}]
        facts = [dict(fact("cycle_s", 18, "Au contrôle le cycle est 18 secondes par boitier.", step="contrôle"), sources=[2]),
                 dict(fact("cycle_s", 160, "Pour les produits B17, le moulage dure 160 secondes.", step="moulage"), sources=[2])]
        p, _, _ = build_project({"segments": rows}, facts)
        by_name = {s['nom']: s for s in p['etapes']}
        self.assertEqual(by_name['contrôle']['cycle_s'], 18)
        self.assertIsNone(by_name['moulage']['cycle_s'])

    def test_cut_quote_cannot_shorten_a_compound_duration(self):
        text = "Après montage, les pièces attendent l'expédition pendant une heure et quinze minutes."
        p, _, _ = build(text, fact("attente_avant_min", 60, "les pièces attendent l'expédition pendant une heure", step="sortie", unit="minutes"),
                        fact("attente_avant_min", 75, text, step="sortie", unit="minutes"))
        self.assertEqual(p["sortie"]["attente_min"], 75)

    def test_step_name_must_be_a_whole_source_word(self):
        p, _, _ = build("La préparation prend 40 secondes.", fact("ordre", "pré", "La préparation prend 40 secondes.", step="", unit=""))
        self.assertEqual(p["etapes"], [])

    def test_vsm_prefers_original_asr_over_speaker_fragments(self):
        from extraction_structuree import prepare_transcript
        t = {"segments": [{"text": "Le cycle est 45 secondes.", "start": 0, "end": 3}],
             "speaker_segments": [{"text": "Le cycle", "speaker": "A"}, {"text": "45", "speaker": "B"}]}
        prepared = prepare_transcript(t)
        self.assertEqual(prepared["speaker_segments"][0]["text"], "Le cycle est 45 secondes.")
        self.assertEqual(prepared["extraction_source"], "asr")
        self.assertEqual(len(t["speaker_segments"]), 2)

    def test_truncated_model_output_is_retried_as_smaller_blocks(self):
        import json
        from extraction_structuree import extract
        text = "Au montage, le cycle est 40 secondes."
        with tempfile.TemporaryDirectory() as folder:
            diagnostic = Path(folder) / "split.json"
            with patch("extraction_structuree.chunks", return_value=[[{"id": 1, "text": text}, {"id": 2, "text": "Fin."}]]), patch("extraction_structuree.request_facts", side_effect=[ValueError("Sortie structurée tronquée"), ([fact("cycle_s", 40, text)], False), ([], False)]) as request:
                p, _ = extract({"segments": [{"text": text}, {"text": "Fin."}]}, "test", diagnostic)
            self.assertEqual(request.call_count, 3)
            self.assertEqual(p["etapes"][0]["cycle_s"], 40)
            self.assertEqual(json.loads(diagnostic.read_text(encoding="utf-8"))["mode"], "llm")

    def test_numeric_string_is_not_an_operation(self):
        p, _, _ = build("Le stock est 10 pièces.", fact("ordre", "10", "Le stock est 10 pièces.", step="", unit=""))
        self.assertEqual(p["etapes"], [])

    def test_negative_measure_is_not_converted_to_positive(self):
        text = "Au montage, le cycle est -5 secondes."
        p, notes, _ = build(text, fact("cycle_s", 5, text))
        self.assertTrue(all(s["cycle_s"] is None for s in p["etapes"]))
        self.assertTrue(any("négative" in n for n in notes))

    def test_partial_model_failure_remains_retryable(self):
        from extraction_structuree import extract
        text = "Au montage, le cycle est 40 secondes."
        with tempfile.TemporaryDirectory() as folder:
            diagnostic = Path(folder) / "partial.json"
            with patch("extraction_structuree.chunks", return_value=[[{"id": 1, "text": text}], [{"id": 1, "text": text}]]), patch("extraction_structuree.request_facts", side_effect=[([fact("cycle_s", 40, text)], False), OSError("interruption")]):
                with self.assertRaises(RuntimeError):
                    extract({"segments": [{"text": text}]}, "test", diagnostic)
            self.assertIn('"mode": "llm_partial"', diagnostic.read_text(encoding="utf-8"))

    def test_fragmented_numbers_keep_their_unit_and_original_positions(self):
        from extraction_structuree import prepare_transcript
        t = prepare_transcript({"speaker_segments": [
            {"text": "Le cycle du montage est", "speaker": "A", "start": 1, "end": 2},
            {"text": "45", "speaker": "A", "start": 2, "end": 3},
            {"text": "secondes.", "speaker": "A", "start": 3, "end": 4}]})
        self.assertEqual(t["speaker_segments"][0]["text"], "Le cycle du montage est 45 secondes.")
        self.assertEqual(t["speaker_segments"][0]["original_source_ids"], [1, 2, 3])
        self.assertEqual(t["speaker_segments"][0]["start"], 1)
        self.assertEqual(t["speaker_segments"][0]["end"], 4)

    def test_preparation_does_not_merge_speakers_or_completed_sentences(self):
        from extraction_structuree import prepare_transcript
        rows = [{"text": "Cycle de", "speaker": "A"}, {"text": "45 secondes.", "speaker": "B"}, {"text": "Le stock est nul.", "speaker": "B"}]
        self.assertEqual(len(prepare_transcript({"speaker_segments": rows})["speaker_segments"]), 3)

    def test_fragment_preparation_accepts_missing_timestamps(self):
        from extraction_structuree import prepare_transcript
        t = prepare_transcript({"speaker_segments": [{"text": "Cycle"}, {"text": "45"}, {"text": "secondes."}]})
        self.assertEqual(t["speaker_segments"][0]["text"], "Cycle 45 secondes.")

    def test_declared_full_step_name_is_preserved(self):
        text = "Les étapes sont réception puis vérification des formulaires. La vérification des formulaires prend 38 secondes."
        p, _, _ = build(text, fact("cycle_s", 38, "La vérification des formulaires prend 38 secondes.", step="vérification"))
        self.assertEqual([s["nom"] for s in p["etapes"]], ["réception", "vérification des formulaires"])
        self.assertEqual(p["etapes"][1]["cycle_s"], 38)

    def test_steps_without_measures_are_retained_without_invented_data(self):
        p, _, _ = build("Les étapes sont lavage puis séchage. Aucun temps n'est mesuré.")
        self.assertEqual([s["nom"] for s in p["etapes"]], ["lavage", "séchage"])
        self.assertTrue(all(s["cycle_s"] is None and s["stock_avant"] is None for s in p["etapes"]))

    def test_default_route_produces_a_project_accepted_by_the_portal(self):
        import os
        from extraction_vsm import extract
        from serveur import check_project
        text = "Au montage, le cycle actuel est de quarante secondes par pièce."
        with patch.dict(os.environ, {"VSM_EXTRACTION_ENGINE": "structured"}), patch("extraction_structuree.request_facts", return_value=([fact("cycle_s", 40, text)], False)):
            p, notes = extract({"segments": [{"text": text}]}, model="test")
        check_project(p, approved=True)
        self.assertEqual(p["etapes"][0]["cycle_s"], 40)
        self.assertTrue(any("structurés" in n for n in notes))

    def test_setup_duration_is_not_a_cycle(self):
        text = "Au montage, le cycle est 40 secondes. Le changement de série prend douze minutes : ce n'est pas le temps de cycle."
        p, _, _ = build(text, fact("cycle_s", 40, text))
        self.assertEqual(p["etapes"][0]["cycle_s"], 40)

    def test_value_added_is_a_part_of_the_cycle_not_a_sum(self):
        text = "Au montage, le cycle est quarante secondes. Sur ces quarante secondes, trente secondes correspondent à de la valeur ajoutée."
        p, _, _ = build(text, fact("cycle_s", 40, text))
        self.assertEqual(p["etapes"][0]["va_s"], 30)

    def test_presence_does_not_conflict_with_net_available_time(self):
        text = "Concernant le temps disponible, nous avons 450 minutes de présence. Le temps net disponible est 420 minutes par jour."
        p, _, _ = build(text, fact("minutes_disponibles_par_jour", 450, text, unit="minutes", step=""))
        self.assertEqual(p["minutes_disponibles_par_jour"], 420)

    def test_rework_uncertainty_does_not_cancel_main_path_wait(self):
        text = "Avant montage, l'attente mesurée est vingt-cinq minutes. Nous n'avons mesuré ni le stock ni le temps de cette boucle de retouche."
        p, _, _ = build(text, fact("attente_avant_min", 25, "Avant montage, l'attente mesurée est vingt-cinq minutes.", unit="minutes"),
                        fact("attente_avant_min", None, "Nous n'avons mesuré ni le stock ni le temps de cette boucle de retouche.", status="incertain"))
        self.assertEqual(p["etapes"][0]["attente_avant_min"], 25)

    def test_named_supplier_is_not_an_operation_actor(self):
        text = "Le fournisseur est Accueil. La réception prend 30 secondes par dossier."
        p, _, _ = build(text, fact("acteur", "Accueil", "Le fournisseur est Accueil.", step="réception", unit=""),
                        fact("cycle_s", 30, "La réception prend 30 secondes par dossier.", step="réception"))
        self.assertEqual(p["fournisseur"], "Accueil")
        self.assertEqual(p["etapes"][0]["acteur"], "")

    def test_total_model_failure_is_not_a_successful_empty_draft(self):
        from extraction_structuree import extract
        with tempfile.TemporaryDirectory() as folder:
            diagnostic = Path(folder) / "extraction.json"
            with patch("extraction_structuree.request_facts", side_effect=OSError("Ollama indisponible")):
                with self.assertRaises(RuntimeError):
                    extract({"segments": [{"text": "Au montage, cycle 40 secondes."}]}, "test", diagnostic)
            self.assertIn('"mode": "llm_error"', diagnostic.read_text(encoding="utf-8"))

    def test_machine_style_step_names_are_normalized(self):
        text = "Le contrôle dimensionnel prend vingt-cinq secondes par pièce. Avant ce contrôle, le stock est zéro et l'attente zéro minute."
        p, _, _ = build(text, fact("cycle_s", 25, text, step="controle_dimensionnel"))
        self.assertEqual(len(p["etapes"]), 1)
        self.assertEqual(p["etapes"][0]["cycle_s"], 25)
        self.assertEqual(p["etapes"][0]["stock_avant"], 0)
        self.assertEqual(p["etapes"][0]["attente_avant_min"], 0)

    def test_after_step_wait_is_not_a_before_step_wait(self):
        text = "L'emballage prend trente secondes. Après emballage, vingt pièces attendent la livraison pendant une heure et demie."
        p, _, _ = build(text, fact("cycle_s", 30, text, step="emballage"))
        self.assertIsNone(p["etapes"][0]["attente_avant_min"])
        self.assertEqual(p["sortie"]["attente_min"], 90)

    def test_information_frequency_is_not_product_demand(self):
        text = "Orbis envoie une commande quotidienne au pilotage."
        p, _, _ = build(text, fact("demande_par_jour", 1, text, step="", unit="commandes par jour"))
        self.assertIsNone(p["demande_par_jour"])

    def test_missing_information_recipient_can_be_recovered_from_source(self):
        text = "Le client est Orbis. Le pilotage est planning. Orbis transmet un programme quotidien au planning."
        p, _, _ = build(text, fact("client", "Orbis", text, step="", unit=""),
                        fact("pilotage", "planning", text, step="", unit=""),
                        fact("information", "programme quotidien", "Orbis transmet un programme quotidien au planning.", step="Orbis", unit=""))
        self.assertEqual([(f["de"], f["vers"]) for f in p["flux_information"]], [("client", "pilotage")])
        self.assertIn("programme quotidien", p["flux_information"][0]["libelle"])

    def test_rephrased_quote_is_replaced_by_an_actual_source_clause(self):
        text = "Avant montage, les pièces attendent quinze minutes."
        p, _, grounded = build(text, fact("attente_avant_min", 15, "L'attente est de 15 minutes.", unit="minutes"))
        self.assertEqual(p["etapes"][0]["attente_avant_min"], 15)
        self.assertEqual(grounded[0]["preuve"], text)
        self.assertTrue(grounded[0]["citation_reparee"])

    def test_value_added_cannot_steal_the_cycle_measurement(self):
        text = "Au montage le cycle est 40 secondes, dont 30 secondes de valeur ajoutée."
        p, _, _ = build(text, fact("cycle_s", 40, text), fact("va_s", 40, text))
        self.assertEqual(p["etapes"][0]["cycle_s"], 40)
        self.assertEqual(p["etapes"][0]["va_s"], 30)

    def test_question_does_not_cancel_a_confirmed_cycle(self):
        text = "Au montage, le cycle est-il de 50 secondes ? Le cycle actuel du montage est de 40 secondes."
        p, _, _ = build(text, fact("cycle_s", 50, text), fact("cycle_s", 40, text))
        self.assertEqual(p["etapes"][0]["cycle_s"], 40)

    def test_empty_unmentioned_fields_are_not_warnings_or_data(self):
        p, notes, _ = build("Bonjour.", dict(fact("client", None, "", step="", unit="", status="incertain"), sources=[]))
        self.assertFalse(p["client"])
        self.assertFalse(any("Fait à vérifier" in n for n in notes))

    def test_hundreds_and_net_time(self):
        text = "Le client demande trois cents pièces par jour. Le temps net disponible est de quatre cent vingt minutes par jour."
        p, _, _ = build(text, fact("demande_par_jour", 300, text, step="", unit="pièces par jour"),
                        fact("minutes_disponibles_par_jour", 420, text, step="", unit="minutes"))
        self.assertEqual((p["demande_par_jour"], p["minutes_disponibles_par_jour"]), (300, 420))

    def test_unrelated_negation_does_not_cancel_cycle_or_zero(self):
        text = "Au montage, le cycle est de quarante secondes. Ce n'est pas le changement de série. Le stock avant montage est zéro pièce, pas une information manquante."
        p, _, _ = build(text, fact("cycle_s", 40, text), fact("stock_avant", 0, text, unit="pièces"))
        self.assertEqual((p["etapes"][0]["cycle_s"], p["etapes"][0]["stock_avant"]), (40, 0))

    def test_unit_conversion_is_supported_by_whole_duration(self):
        text = "Le montage prend une minute et quinze secondes par pièce."
        p, _, _ = build(text, fact("cycle_s", 75, text))
        self.assertEqual(p["etapes"][0]["cycle_s"], 75)

    def test_units_cannot_be_recombined(self):
        text = "Au montage, quatre secondes de cycle et neuf minutes d'attente."
        p, notes, _ = build(text, fact("cycle_s", 4, text, unit="minutes"))
        self.assertNotEqual(p["etapes"][0]["cycle_s"], 240)
        self.assertEqual(p["etapes"][0]["attente_avant_min"], 9)
        self.assertTrue(any("Nombre et unité" in n for n in notes))

    def test_conflict_is_limited_to_one_field(self):
        text = "Au montage, le cycle prend 40 secondes, ou 50 secondes selon les deux relevés. Le stock avant montage est de douze pièces."
        p, notes, _ = build(text, fact("cycle_s", 40, text), fact("cycle_s", 50, text),
                            fact("stock_avant", 12, text, unit="pièces"))
        self.assertIsNone(p["etapes"][0]["cycle_s"])
        self.assertEqual(p["etapes"][0]["stock_avant"], 12)
        self.assertTrue(any("Conflit" in n for n in notes))

    def test_repeat_does_not_create_conflict(self):
        text = "Au montage, le cycle actuel est de 40 secondes. Je confirme 40 secondes."
        f = fact("cycle_s", 40, text)
        p, _, _ = build(text, f, dict(f))
        self.assertEqual(p["etapes"][0]["cycle_s"], 40)

    def test_corrected_value_and_target_do_not_conflict(self):
        text = "Au montage, j'avais relevé 90 secondes. Je corrige : le cycle actuel est de 80 secondes. L'objectif est de 60 secondes."
        p, _, _ = build(text, fact("cycle_s", 90, "Au montage, j'avais relevé 90 secondes."),
                        fact("cycle_s", 80, "Je corrige : le cycle actuel est de 80 secondes."),
                        fact("cycle_s", 60, "L'objectif est de 60 secondes."))
        self.assertEqual(p["etapes"][0]["cycle_s"], 80)

    def test_a_lot_does_not_remove_responsible_person(self):
        text = "Au montage, Salma est responsable. Le lot de dix pièces prend cinq minutes."
        p, _, _ = build(text, fact("acteur", "Salma", text, unit=""), fact("cycle_s", 5, text, unit="minutes"))
        self.assertEqual(p["etapes"][0]["acteur"], "Salma")
        self.assertIsNone(p["etapes"][0]["cycle_s"])

    def test_false_quote_cannot_create_measurement(self):
        p, notes, _ = build("Au montage le cycle est 40 secondes.", fact("cycle_s", 50, "Au montage le cycle est 50 secondes."))
        self.assertEqual(p["etapes"][0]["cycle_s"], 40)
        self.assertTrue(any("Citation" in n for n in notes))

    def test_other_reference_is_excluded(self):
        text = "Nous étudions la référence B12, au montage. Pour les B24 le cycle de montage est de 120 secondes."
        p, _, _ = build(text, fact("cycle_s", 120, text, reference="B24"))
        self.assertFalse(p["etapes"])

    def test_null_conflict_has_a_review_note(self):
        text = "Montage : le cycle est inconnu, les relevés sont contradictoires."
        p, notes, _ = build(text, fact("cycle_s", None, text, status="conflit"))
        self.assertIsNone(p["etapes"][0]["cycle_s"])
        self.assertTrue(any("Conflit" in n for n in notes))

    def test_material_transfer_does_not_become_information(self):
        text = "De Découpe à Montage les pièces avancent en FIFO."
        p, _, _ = build(text, fact("ordre", "", text, step="", unit="", etapes=["Découpe", "Montage"]),
                        fact("transfert", "FIFO", text, step="Découpe", unit="", vers="Montage"))
        self.assertEqual(p["etapes"][0]["transfert"], "Transfert")
        self.assertEqual(p["etapes"][1]["transfert"], "FIFO")
        self.assertFalse(p["flux_information"])

    def test_rework_is_an_explicit_warning(self):
        text = "Les pièces retournent au montage pour retouche, sans mesure du temps."
        p, notes, _ = build(text, fact("retouche", "Retour au montage, temps inconnu", text, unit=""))
        self.assertFalse(p["etapes"])
        self.assertTrue(any("retouche" in n for n in notes))
