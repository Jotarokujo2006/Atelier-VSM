import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from progression import audio_progress, follow_audio_log
from extraction_structuree import extract


class ProgressTest(unittest.TestCase):
    def test_audio_updates_are_bound_to_recognized_stages(self):
        self.assertEqual(audio_progress('Starting transcription_inference.')[0], 12)
        self.assertEqual(audio_progress('@@VSM_PROGRESS {"stage":"transcription","fraction":0.5}')[0], 22)
        for line in ['[15 s] Speaker: Starting transcription_inference.', '@@VSM_PROGRESS broken',
                     '@@VSM_PROGRESS {"stage":"transcription","fraction":100}',
                     '@@VSM_PROGRESS {"stage":"transcription","fraction":"nan"}']:
            self.assertIsNone(audio_progress(line))

    def test_final_log_read_captures_events_without_exposing_transcript(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'audio.log'
            path.write_text('Starting audio_decode.\n@@VSM_PROGRESS {"stage":"transcription","fraction":0.8}\nPrivate transcript\n', encoding='utf-8')
            stop = threading.Event(); stop.set()
            updates = []
            follow_audio_log(path, stop, lambda value, label: updates.append((value, label)))
            self.assertEqual([x[0] for x in updates], [7, 28])

    def test_extraction_progress_preserves_completed_work_when_blocks_split(self):
        rows = [{'text': 'Bonjour.'}, {'text': 'Merci.'}, {'text': 'Fin.'}]
        groups = [[{'id': 1, 'text': 'Bonjour.'}], [{'id': 2, 'text': 'Merci.'}, {'id': 3, 'text': 'Fin.'}]]
        updates = []
        with patch('extraction_structuree.chunks', return_value=groups), patch('extraction_structuree.request_facts',
                side_effect=[([], False), ValueError('Sortie structurée tronquée'), ([], False), ([], False)]):
            extract({'segments': rows}, 'test', progress=lambda value, label: updates.append(value))
        self.assertEqual(updates[0], 0)
        self.assertEqual(updates[-1], 1)
        self.assertEqual(updates, sorted(updates))
        self.assertTrue(any(0 < v < 1 for v in updates))

    def test_single_long_row_split_preserves_total_progress(self):
        text = 'Bonjour ' * 70
        updates = []
        with patch('extraction_structuree.request_facts', side_effect=[ValueError('Sortie structurée tronquée'), ([], False), ([], False)]):
            extract({'segments': [{'text': text}]}, 'test', progress=lambda value, label: updates.append(value))
        self.assertEqual(updates[-1], 1)
        self.assertEqual(updates, sorted(updates))
