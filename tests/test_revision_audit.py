import unittest
from copy import deepcopy

from audit_vsm import reconcile_draft
from extraction_structuree import empty_project
from revisions_vsm import retain_edits
from verification_vsm import build_review


class RevisionTest(unittest.TestCase):
    def setUp(self):
        self.p = empty_project({})
        self.p["etapes"] = [
            dict(id="one", nom="Sciage", cycle_s=48, acteur="", va_s=None,
                 attente_avant_min=None, stock_avant=None, transfert="Transfert")]
        self.initial = deepcopy(self.p)
        self.initial["etapes"][0].update(id="old", cycle_s=30)
        self.saved = deepcopy(self.initial)
        self.saved["etapes"][0].update(cycle_s=34, acteur="Amal")
        self.before = dict(initial=self.initial, project=self.saved, approved=False, verification={})

    def test_corrected_transcript_disagrees_with_manual_measure(self):
        target = dict(scope="etape", id="one", champ="cycle_s")
        facts = [dict(cible=target, value=48, sources=[1], preuve="48 secondes", status="actuel")]
        review = build_review(self.p, facts, [dict(text="48 secondes", start=11)])
        retain_edits(self.before, self.p, review, [])
        self.assertEqual(self.p["etapes"][0]["cycle_s"], 34)
        issue = next(i for i in review["issues"] if i["target"] == target)
        self.assertEqual((issue["kind"], issue["status"]), ("retained", "pending"))
        self.assertEqual(issue["sources"][0]["value"], 48)
        self.assertEqual(issue["sources"][0]["start"], 11)

    def test_new_value_can_fill_a_previously_unknown_field(self):
        self.saved["etapes"][0]["cycle_s"] = None
        self.before["approved"] = True
        retain_edits(self.before, self.p, dict(issues=[]), [])
        self.assertEqual(self.p["etapes"][0]["cycle_s"], 48)

    def test_storage_needs_stock_but_no_cycle_or_va(self):
        self.p["etapes"][0].update(type="stockage", cycle_s=None)
        review = build_review(self.p, [], [])
        fields = {i["target"].get("champ") for i in review["issues"]}
        self.assertIn("stock_avant", fields)
        self.assertFalse({"cycle_s", "va_s"} & fields)

    def test_repeated_operation_remains_ambiguous(self):
        self.p["etapes"].append(dict(self.p["etapes"][0], id="two"))
        review = dict(issues=[])
        retain_edits(self.before, self.p, review, [])
        self.assertTrue(all(not s["acteur"] for s in self.p["etapes"]))
        self.assertEqual(review["issues"][0]["status"], "pending")

    def test_communication_and_explicit_zero(self):
        rows = [dict(text="Le client envoie une commande à la planification. Aucun stock avant le sciage.")]
        facts = []
        reconcile_draft(self.p, rows, facts, [])
        self.assertEqual(self.p["etapes"][0]["stock_avant"], 0)
        flow = self.p["flux_information"][0]
        self.assertEqual((flow["de"], flow["vers"]), ("client", "pilotage"))
        self.assertTrue(all(f["sources"] == [1] for f in facts))

    def test_no_invented_flow_for_negative_or_future_statement(self):
        for phrase in ("Le client ne transmet pas de commande à la planification.",
                       "Demain le client envoie le programme à la planification."):
            reconcile_draft(self.p, [dict(text=phrase)], [], [])
            self.assertFalse(self.p["flux_information"])

    def test_explicit_correction_is_local_to_operation(self):
        rows = [dict(text="Je corrige, le cycle du sciage est de 41 secondes.")]
        reconcile_draft(self.p, rows, [], [])
        self.assertEqual(self.p["etapes"][0]["cycle_s"], 41)

    def test_audit_citation_spans_two_speakers_and_is_unique(self):
        rows = [dict(text="Démarrage.", start=0), dict(text="Les commandes ?", start=8),
                dict(text="On les transmet le lundi.", start=11), dict(text="Cycle 38 s.", start=17)]
        quote = "Les commandes ? On les transmet le lundi."
        notes = ["Contrôle global · "+quote, "Communication à vérifier · "+quote,
                 "Communication à vérifier · Cycle 38 s.", "Contrôle global · Texte inventé."]
        review = build_review(self.p, [], rows, notes)
        alerts = [i for i in review["issues"] if i["kind"] == "audit"]
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["sources"][0]["start"], 8)
