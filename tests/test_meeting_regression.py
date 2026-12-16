import unittest

from extraction_structuree import build_project, prepare_transcript


class MeetingRegression(unittest.TestCase):
    def draft(self, *lines):
        rows = [{"text": line, "start": i * 5, "end": i * 5 + 4}
                for i, line in enumerate(lines)]
        transcript = prepare_transcript({"segments": rows, "speaker_segments": rows})
        return build_project(transcript, [])[0]

    def test_calendar(self):
        for period in ("mois", "semaine", "trimestre"):
            with self.subTest(period=period):
                line = f"Le client demande 500 cartons par {period}."
                self.assertIsNone(self.draft(line)["demande_par_jour"])
                self.assertEqual(self.draft(line, "Cela fait 25 cartons par jour.")["demande_par_jour"], 25)

    def test_packed_operations(self):
        project = self.draft("Usinage cycle 5 minutes stock avant vernissage 15 supports vernissage cycle 2 minutes")
        self.assertEqual([(s["cycle_s"], s["stock_avant"]) for s in project["etapes"]],
                         [(300, None), (120, 15)])

    def test_defects_are_not_orders(self):
        self.assertIsNone(self.draft("Le client demande de limiter les rebuts a 5 pieces par jour.")["demande_par_jour"])
