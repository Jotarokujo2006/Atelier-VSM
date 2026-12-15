import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from speech_recovery import accept_recovery
from transcribe import label_words


class AudioEdges(unittest.TestCase):
    def test_recovery_units(self):
        for text in ("30 secondes", "2,5 min", "80 %", "12 pièces", "45s"):
            row = dict(words=[dict(start=1, end=2, text=text)])
            self.assertEqual(accept_recovery([row], [[0, 3]])[0]["text"], text)
            self.assertFalse(accept_recovery([dict(row, avg_logprob=-2)], [[0, 3]]))
        for text in ("42", "euh", "5 salut"):
            self.assertFalse(accept_recovery([dict(words=[dict(start=1, end=2, text=text)])], [[0, 3]]))

    def test_padded_windows(self):
        words = [dict(start=24.9, end=25.1, text=" temps"),
                 dict(start=25.1, end=25.5, text=" moyen")]
        rows = [dict(window=w, words=words) for w in [(0, 25), (25, 50)]]
        recovered = accept_recovery(rows, [[0, 50]])
        self.assertEqual([r["text"] for r in recovered], ["temps moyen"])
        self.assertEqual(recovered[0]["start"], 25)

    def test_nearby_competitor(self):
        turns = [dict(start=1.13, end=2, speaker="B"), dict(start=0, end=.91, speaker="A")]
        data = dict(speaker_turns=turns, segments=[dict(words=[dict(start=1, end=1, text=" oui")])])
        self.assertIsNone(label_words(data)["speaker_segments"][0]["speaker"])

    def test_long_nested_turn(self):
        turns = [dict(start=1, end=2, speaker="B"), dict(start=0, end=10, speaker="A")]
        data = dict(speaker_turns=turns, segments=[dict(words=[dict(start=8, end=9, text=" oui")])])
        self.assertEqual(label_words(data)["speaker_segments"][0]["speaker"], "A")

    def test_quantity_across_boundary(self):
        words = [dict(start=24.6, end=24.9, text=" 30"),
                 dict(start=25.1, end=25.5, text=" secondes")]
        rows = [dict(window=w, words=words) for w in [(0, 25), (25, 50)]]
        recovered = accept_recovery(rows, [[0, 50]])
        self.assertEqual([r["text"] for r in recovered], ["30", "secondes"])

    def test_repetition_is_not_recovered(self):
        row = dict(words=[dict(start=1, end=2, text=" voilà merci" * 4)])
        self.assertFalse(accept_recovery([row], [[0, 3]]))

    def test_measurement_forms(self):
        from measurement_review import review_measurements
        for text in ("45 secondes", "2,5 heures", "1h15", "2 minutes 30",
                     "quatre-vingt-cinq pour cent", "1 heure et 15 minutes",
                     "deux virgule cinq heures", "180°C", "4,25%", "cent vingt pièces"):
            result = review_measurements([(dict(start=2, end=3, text=text), 0)])
            self.assertEqual([m["text"] for m in result], [text])
        self.assertFalse(review_measurements([(dict(start=0, end=1, text="un poste le 12/03"), 0)]))

    def test_correction_preserves_both_values(self):
        data = dict(speaker_turns=[dict(start=0, end=5, speaker="A")],
                    segments=[dict(words=[dict(start=i, end=i+1, text=t)
                              for i, t in enumerate([" 50", " secondes,", " je corrige,", " 15", " secondes."])])])
        result = label_words(data)
        items = result["measurement_candidates"]
        self.assertEqual([(m["text"],m["start"],m["end"]) for m in items],
                         [("50 secondes",0,2),("15 secondes",3,5)])
        self.assertTrue(all(m["review_required"] for m in items))
        self.assertTrue(result["speaker_segments"][0]["review_required"])
        self.assertEqual(result["speaker_segments"][0]["text"],"50 secondes, je corrige, 15 secondes.")

    def test_split_measurement_requires_review(self):
        data = dict(speaker_turns=[dict(start=0, end=1, speaker="A"),dict(start=1, end=2, speaker="B")],
                    segments=[dict(words=[dict(start=0,end=1,text=" 30"),
                                         dict(start=1,end=2,text=" minutes")])])
        result = label_words(data)
        item = result["measurement_candidates"][0]
        self.assertIsNone(item["speaker"])
        self.assertTrue(item["review_required"])
        self.assertTrue(all(r["review_required"] for r in result["speaker_segments"]))
        data["segments"][0]["words"][1].update(start=5,end=6)
        self.assertFalse(label_words(data)["measurement_candidates"])

    def test_correction_stops_at_next_measurement(self):
        from measurement_review import review_measurements
        items = review_measurements([(dict(start=0, end=4, text="50 s, je corrige, 15 s. Rebut 3 %."), 0)])
        self.assertEqual([m["correction_nearby"] for m in items], [True, True, False])

    def test_review_html_escapes_transcript(self):
        from review_audio import build_review
        from unittest.mock import patch
        result = label_words(dict(segments=[dict(words=[dict(start=0,end=1,text=" 10 s <script>")])],
                                  speaker_turns=[]))
        result["source_file"] = "<script>"
        with patch("review_audio.audio_clip", return_value="abc"):
            html = build_review(result, None)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("base64,abc", html)

    def test_styles_do_not_share_cached_transcripts(self):
        import json
        import tempfile
        from types import SimpleNamespace
        from unittest.mock import patch
        from transcribe import main
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            src = root / "input.wav"
            src.touch()
            options = [str(src), "--whisper-only", "--whisper-device", "cpu",
                       "--output-dir", folder, "--cache-dir", str(root/"cache"), "--overwrite"]
            with patch.dict(sys.modules, {"faster_whisper":SimpleNamespace(WhisperModel=object)}), \
                 patch("transcribe.decode_audio",return_value=[]), \
                 patch("transcribe.recognize",return_value=([],SimpleNamespace(duration=1, language="fr"))) as asr:
                for flag in ([], ["--verbatim-fr"], []):
                    self.assertEqual(main(options + flag), 0)
                    doc = json.loads((root/"input.json").read_text())
                    self.assertEqual(doc.get("transcription_style"), "verbatim_fr" if flag else None)
                self.assertEqual(asr.call_count, 2)
