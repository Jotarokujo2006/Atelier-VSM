import io
import json
import os
import unittest
from unittest.mock import patch

from extraction_globale import request_meeting


class GlobalExtractionTest(unittest.TestCase):
    def test_local_sends_every_segment_in_one_request(self):
        rows = [{"text": "Decoupe, cycle 30 secondes."},
                {"text": "Je corrige, 45 secondes."}]
        response = {"message": {"content": '{"faits":[]}'}, "done_reason": "stop"}
        with patch("extraction_globale.urlopen", return_value=io.BytesIO(json.dumps(response).encode())) as send:
            self.assertEqual(request_meeting(rows, "qwen", "global"), [])
        send.assert_called_once()
        data = json.loads(send.call_args.args[0].data)
        self.assertEqual(json.loads(data["messages"][-1]["content"]),
                         [{"id": i, **row} for i, row in enumerate(rows, 1)])

    def test_remote_requires_explicit_configuration(self):
        with patch.dict(os.environ, {"VSM_API_URL": "", "VSM_API_KEY": ""}), patch("extraction_globale.urlopen") as send:
            with self.assertRaises(RuntimeError):
                request_meeting([], "modele", "api")
        send.assert_not_called()

    def test_remote_parses_chat_completion(self):
        response = {"choices": [{"message": {"content": '{"faits":[]}'}, "finish_reason": "stop"}]}
        with patch.dict(os.environ, {"VSM_API_URL": "https://example.invalid/v1", "VSM_API_KEY": "test-key"}):
            with patch("extraction_globale.urlopen", return_value=io.BytesIO(json.dumps(response).encode())) as send:
                self.assertEqual(request_meeting([{"text": "Decoupe"}], "modele", "api"), [])
        self.assertEqual(send.call_args.args[0].full_url, "https://example.invalid/v1/chat/completions")
