import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from speech_recovery import uncovered_speech, recover_missing_speech, accept_recovery, repair_windows


class SpeechRecoveryTests(unittest.TestCase):
    def test_short_turns_separated_by_breaths_form_one_missing_passage(self):
        segments = [{'start': 0, 'end': 3, 'text': 'Avant'}, {'start': 8, 'end': 10, 'text': 'AprÃ¨s'}]
        turns = [{'start': 0, 'end': 3, 'speaker': 'A'}, {'start': 3.2, 'end': 5, 'speaker': 'B'},
                 {'start': 5.3, 'end': 8, 'speaker': 'B'}, {'start': 8, 'end': 10, 'speaker': 'C'}]
        self.assertEqual(uncovered_speech(segments, turns), [[3.0, 8.0]])

    def test_gap_detected_between_existing_segments(self):
        segments = [{'start': 0, 'end': 3, 'text': 'Avant'}, {'start': 8, 'end': 10, 'text': 'AprÃ¨s'}]
        turns = [{'start': 0, 'end': 10, 'speaker': 'SPEAKER_00'}]
        self.assertEqual(uncovered_speech(segments, turns), [[3.0, 8.0]])

    def test_silence_is_not_a_missing_transcript(self):
        segments = [{'start': 0, 'end': 3, 'text': 'Avant'}, {'start': 8, 'end': 10, 'text': 'AprÃ¨s'}]
        turns = [{'start': 0, 'end': 3, 'speaker': 'A'}, {'start': 8, 'end': 10, 'speaker': 'B'}]
        self.assertEqual(uncovered_speech(segments, turns), [])

    def test_padding_words_are_not_duplicated(self):
        rows = [{'words': [{'start': 2, 'end': 2.5, 'text': ' Avant'},
                           {'start': 3, 'end': 5, 'text': ' Cycle'},
                           {'start': 5, 'end': 8, 'text': ' mesurÃ©'},
                           {'start': 8, 'end': 9, 'text': ' AprÃ¨s'}]}]
        result = accept_recovery(rows, [[3, 8]])
        self.assertEqual(result[0]['text'], 'Cycle mesurÃ©')
        self.assertEqual((result[0]['start'], result[0]['end']), (3, 8))

    def test_low_confidence_recovery_is_rejected(self):
        rows = [{'avg_logprob': -2, 'words': [{'start': 3, 'end': 7, 'text': ' faux texte'}]}]
        self.assertEqual(accept_recovery(rows, [[3, 8]]), [])

    def test_unresolved_gap_is_reported(self):
        result = {'segments': [], 'speaker_turns': [{'start': 2, 'end': 6, 'speaker': 'A'}]}
        recover_missing_speech(result, None, lambda *_: [])
        self.assertEqual(result['speech_recovery']['unresolved_gaps'], [[2.0, 6.0]])
        self.assertTrue(result['quality_warnings'])

    def test_recovered_text_reaches_asr_segments(self):
        result = {'segments': [], 'speaker_turns': [{'start': 0, 'end': 4, 'speaker': 'A'}]}
        rows = [{'words': [{'start': 0, 'end': 2, 'text': ' Cycle'}, {'start': 2, 'end': 4, 'text': ' mesurÃ©'}]}]
        recover_missing_speech(result, None, lambda *_: rows)
        self.assertEqual(result['text'], 'Cycle mesurÃ©')
        self.assertEqual(result['speech_recovery']['unresolved_gaps'], [])

    def test_long_missing_intervals_are_bounded(self):
        self.assertEqual(repair_windows([[0, 60]]), [[0, 25], [25, 50], [50, 60]])
