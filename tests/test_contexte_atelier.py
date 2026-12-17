import unittest
from contexte_atelier import reconcile


class Workshop(unittest.TestCase):
    def run_case(self, lines, guesses=False):
        steps = [dict(id=name, nom=name, cycle_s=None, stock_avant=None, transfert="Transfert")
                 for name in ("Finition", "Usinage", "lot de 25")]
        p = dict(etapes=steps, sortie={}, flux_information=[], pilotage="planification")
        facts = []
        reconcile(p, [{"text": t} for t in lines], facts, [], guesses, False)
        return p, facts

    def test_batch_withdrawal_and_future(self):
        p, facts = self.run_case([
            "À l'usinage, par lot de 25.", "Le cycle dure 32 secondes.",
            "Le supermarché entre usinage et la finition contient 320 pièces.",
            "On prélève 40 pièces, une carte Kanban déclenche le réapprovisionnement.",
            "À la finition, chacun traite une pièce en 44 secondes.",
            "Le stock de produits finis atteint 1 250 pièces.",
            "Pour l'état futur, on vise un cycle de 11 secondes."])
        self.assertEqual([(s["nom"], s["cycle_s"], s["stock_avant"]) for s in p["etapes"]],
                         [("Usinage", 32, None), ("Finition", 44, 320)])
        self.assertEqual(p["sortie"]["stock"], 1250)
        self.assertEqual(p["etapes"][1]["transfert"], "Tiré")
        self.assertTrue(any(f["value"] == 32 and f["sources"] == [1, 2] for f in facts))

    def test_fifo_and_guesses(self):
        lines = ["La planification envoie les ordres de fabrication via ERP.",
                 "À l'usinage, le cycle dure 9 secondes.", "File FIFO de 160 places.",
                 "Elle contient 70 pièces à la finition.", "Le cycle dure 24 secondes."]
        p, _ = self.run_case(lines)
        self.assertEqual(p["flux_information"], [])
        self.assertEqual(p["etapes"][1]["stock_avant"], 70)
        self.assertEqual(p["etapes"][1]["transfert"], "FIFO")
        p, _ = self.run_case(lines, True)
        self.assertIn("Approximatif", p["flux_information"][0]["libelle"])

    def test_disagreement(self):
        p, _ = self.run_case(["À l'usinage, le cycle dure 9 secondes.",
                              "Le cycle dure 11 secondes.", "À la finition, le réglage prend 45 minutes."])
        self.assertTrue(all(s["cycle_s"] is None for s in p["etapes"]))

