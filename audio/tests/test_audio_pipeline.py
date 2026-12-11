"""Lightweight tests; no model downloads or audio inference needed."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from diarization import build_timeline, validate_profile, adaptive_profile, accept_adaptive_candidate, BASELINE_PROFILE, GENERAL_PROFILE, SHORT_TURN_PROFILE
from transcribe import label_words, lexical_words, main


def turn(start, end, speaker):
    return dict(start=start, end=end, speaker=speaker)


def word(start, end, text=' bon', probability=0.9):
    return dict(start=start, end=end, text=text, probability=probability)


class AudioPipelineTests(unittest.TestCase):
    def test_overlap_timeline(self):
        spans = build_timeline([turn(0, 2, 'SPEAKER_00'), turn(1, 3, 'SPEAKER_01')])
        self.assertEqual(spans[1], {'start': 1, 'end': 2, 'speakers': ['SPEAKER_00', 'SPEAKER_01']})

    def test_nearby_attribution_remains_uncertain(self):
        result = dict(segments=[dict(words=[word(0.01, 0.09)])], speaker_turns=[turn(0.1, 1, 'SPEAKER_00')])
        new = label_words(result.copy())
        self.assertEqual(new['speaker_segments'][0]['speaker'], 'SPEAKER_00')
        self.assertTrue(new['speaker_segments'][0]['uncertain'])
        self.assertEqual(new['review_summary']['nearby_attributed_words'], 1)
        self.assertIsNone(label_words(result.copy(), 0)['speaker_segments'][0]['speaker'])

    def test_ambiguous_gap_stays_unknown(self):
        result = dict(segments=[dict(words=[word(.99, 1.01)])],
                      speaker_turns=[turn(0, .95, 'SPEAKER_00'), turn(1.05, 2, 'SPEAKER_01')])
        self.assertIsNone(label_words(result)['speaker_segments'][0]['speaker'])

    def test_low_confidence_quantity(self):
        result = dict(segments=[dict(words=[word(0.1, 0.3, ' 45', .8), word(.3, .5, ' secondes', .4)])],
                      speaker_turns=[turn(0, 1, 'SPEAKER_00')])
        row = label_words(result)['speaker_segments'][0]
        self.assertTrue(row['review_required'])
        self.assertTrue(row['contains_quantity'])
        self.assertEqual(row['min_word_probability'], .4)

    def test_lexical_confidence(self):
        self.assertEqual(lexical_words([word(0, .2, ' 4', .9), word(.2, .3, '5', .3)])[0]['probability'], .3)

    def test_profile_bounds(self):
        validate_profile([.6, .07, .8], .1)
        with self.assertRaises(ValueError):
            validate_profile([.9, .07, .8])
        with self.assertRaises(ValueError):
            validate_profile(None, .01)

    def test_adaptive_routing(self):
        self.assertEqual(adaptive_profile([turn(0, 3, 'SPEAKER_00')]), BASELINE_PROFILE)
        self.assertEqual(adaptive_profile([turn(0, 3, 'SPEAKER_00'), turn(4, 6, 'SPEAKER_01')]), SHORT_TURN_PROFILE)
        self.assertEqual(adaptive_profile([turn(0, 3, 'SPEAKER_00'), turn(1, 4, 'SPEAKER_01')]), GENERAL_PROFILE)
        self.assertEqual(adaptive_profile([]), BASELINE_PROFILE)

    def test_adaptive_overclustering_guard(self):
        baseline = [turn(i, i+1, str(i)) for i in range(5)]
        inflated = [turn(i, i+1, str(i)) for i in range(8)]
        self.assertFalse(accept_adaptive_candidate(baseline, inflated, GENERAL_PROFILE))
        self.assertTrue(accept_adaptive_candidate(baseline[:2], baseline[:4], SHORT_TURN_PROFILE))

    def test_relabel_without_inference(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            audio = root/'audio.wav'
            audio.touch()
            old = root/'old.json'
            new = root/'new.json'
            old.write_text(json.dumps(dict(source_file=audio.name, language='fr', segments=[dict(words=[word(.1, .2)])],
                                           speaker_turns=[turn(0, 1, 'SPEAKER_00')])))
            new.write_text(json.dumps(dict(source_file=audio.name, speaker_turns=[turn(0, 1, 'SPEAKER_03')],
                                           exclusive_turns=[turn(0, 1, 'SPEAKER_03')], threshold=.65, fa=.12, fb=.4)))
            self.assertEqual(main([str(audio), '--reuse-results', str(old), '--relabel-with', str(new),
                                   '--no-align-words', '--output-dir', str(root/'output')]), 0)
            output = json.loads((root/'output/audio.json').read_text())
            self.assertEqual(output['speaker_segments'][0]['speaker'], 'SPEAKER_03')
            self.assertEqual(output['diarization_profile']['threshold'], .65)
            self.assertEqual(len(output['source_sha256']), 64)
            audio.write_bytes(b'different recording')
            self.assertEqual(main([str(audio), '--reuse-results', str(root/'output/audio.json'),
                                   '--no-align-words', '--output-dir', str(root/'mismatch')]), 1)
            self.assertFalse((root/'mismatch/audio.json').exists())


if __name__ == '__main__':
    unittest.main()
