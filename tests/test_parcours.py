import unittest
from unittest.mock import patch
from extraction_structuree import extract
from parcours_vsm import verified_route, has_measures
from serveur import check_project


class RouteTest(unittest.TestCase):
    def setUp(self):
        self.rows = [{"text": "À la réception puis au lavage, ensuite au séchage."},
                     {"text": "Un autre produit passe au broyage."},
                     {"text": "Le client envoie les commandes au secrétariat."},
                     {"text": "Le secrétariat transmet les ordres à la planification."}]
        self.result = dict(parcours=[dict(extrait=x, nom=x) for x in
                                     ("réception", "lavage", "séchage", "broyage", "usinage")],
                           pilotage="planification", branche="", messages=[
                               dict(extrait=self.rows[2]["text"], emetteur="client", destinataire="secrétariat"),
                               dict(extrait=self.rows[3]["text"], emetteur="secrétariat", destinataire="planification")])

    def test_no_numbers_needed(self):
        with patch("parcours_vsm.request_route", return_value=self.result), patch("extraction_structuree.request_facts") as numeric:
            p, notes = extract({"segments": self.rows}, "test")
            numeric.assert_not_called()
        self.assertEqual([s["nom"] for s in p["etapes"]], ["réception", "lavage", "séchage"])
        self.assertTrue(all(s["cycle_s"] is None for s in p["etapes"]))
        self.assertEqual([(f["de"],f["vers"]) for f in p["flux_information"]],
                         [("client","relais"),("relais","pilotage")])
        self.assertTrue(any("secondaire" in n for n in notes))
        check_project(p, True)

    def test_no_invented_endpoints(self):
        self.result["messages"][0]["destinataire"] = "magasin"
        self.assertEqual(len(verified_route(self.rows, self.result)[1]), 1)

    def test_repeated_control(self):
        rows = [dict(text=t) for t in ("contrôle", "assemblage", "contrôle")]
        self.result["parcours"] = [dict(extrait=r["text"], nom=r["text"]) for r in rows]
        route = verified_route(rows,self.result)[0]
        self.assertEqual([item[2] for item in route], [[1],[2],[3]])

    def test_numbers_keep_second_pass(self):
        self.assertTrue(has_measures([{"text":"Le séchage dure quarante secondes."}]))
        self.assertTrue(has_measures([{"text":"Attente de 15 min."}]))

