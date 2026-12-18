import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from benchmark_groq import DATA, MODEL, URL, benchmark, read, score
from extraction_globale import request_meeting
from extraction_structuree import SCHEMA


class GroqTest(unittest.TestCase):
    def test_network_cut_during_body_read(self):
        from http.client import IncompleteRead
        from extraction_globale import GroqConnectionError
        with patch("extraction_globale.build_opener") as make:
            make.return_value.open.return_value.__enter__.return_value.read.side_effect = IncompleteRead(b"{")
            with self.assertRaises(GroqConnectionError):
                request_meeting([], MODEL, "api", groq_key="mock-key")
            make.return_value.open.assert_called_once()

    def test_invalid_pasted_key_stops_before_network(self):
        with patch("extraction_globale.send_groq") as send:
            for bad in ("Bearer invalid", "first\nsecond", '"quoted"', "secret🔐"):
                with self.assertRaisesRegex(RuntimeError, "Clé Groq invalide") as error:
                    request_meeting([], MODEL, "api", groq_key=bad)
                self.assertNotIn(bad, str(error.exception))
            send.assert_not_called()

    def test_malformed_completion_retries_once(self):
        def reply(content):
            choice = {"finish_reason": "stop", "message": {"content": content}}
            return io.BytesIO(json.dumps({"choices": [choice]}).encode())
        for malformed in (None, '{"faits":', "{}", '{"faits":[123]}'):
            with patch("extraction_globale.send_groq", side_effect=[reply(malformed), reply('{"faits":[]}')]) as send:
                self.assertEqual(request_meeting([], MODEL, "api", groq_key="mock-key"), [])
                self.assertEqual(send.call_count, 2)

    def test_offline_error_is_actionable(self):
        with patch("extraction_globale.build_opener") as make:
            make.return_value.open.side_effect = OSError("network unavailable")
            with self.assertRaisesRegex(RuntimeError, "api.groq.com"):
                request_meeting([], MODEL, "api", groq_key="mock-key")
            make.return_value.open.assert_called_once()

    def test_qwen_baseline(self):
        checks = score(read(DATA / "qwen.json"))
        self.assertEqual(len(checks), 36)
        self.assertEqual(sum(t["ok"] for t in checks), 20)

    def test_no_key_no_send(self):
        with TemporaryDirectory() as tmp, patch("extraction_globale.send_groq") as send:
            with self.assertRaisesRegex(RuntimeError, "Clé absente"):
                benchmark(" ", Path(tmp) / "result")
            send.assert_not_called()

    def test_private_simulation(self):
        response = {"choices": [{"message": {"content": '{"faits":[]}'}, "finish_reason": "stop"}]}
        with TemporaryDirectory() as tmp, patch.dict(os.environ, VSM_EXTRACTION_ENGINE="structured",
                VSM_API_URL="https://example.invalid"), patch("extraction_globale.build_opener") as make:
            make.return_value.open.return_value = io.BytesIO(json.dumps(response).encode())
            folder = Path(tmp) / "result"
            benchmark("test-secret-placeholder", folder)
            make.return_value.open.assert_called_once()
            request = make.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url, URL + "/chat/completions")
            self.assertEqual(request.get_header("User-agent"), "Atelier-VSM/1.0")
            self.assertEqual(request.get_header("Authorization"), "Bearer test-secret-placeholder")
            payload = json.loads(request.data.decode())
            self.assertEqual(payload["model"], MODEL)
            self.assertEqual(payload["max_completion_tokens"], 5200)
            spec = payload["response_format"]["json_schema"]
            self.assertTrue(spec["strict"])
            item = spec["schema"]["properties"]["faits"]["items"]
            self.assertEqual(set(item["required"]), set(item["properties"]))
            self.assertFalse(item["additionalProperties"])
            self.assertNotIn("reference", SCHEMA["properties"]["faits"]["items"]["required"])
            rows = json.loads(payload["messages"][1]["content"])
            self.assertEqual(len(rows), 24)
            self.assertTrue(all(set(r) == {"text", "id"} for r in rows))
            self.assertEqual(os.environ["VSM_EXTRACTION_ENGINE"], "structured")
            self.assertEqual(os.environ["VSM_API_URL"], "https://example.invalid")
            self.assertEqual(len(read(folder / "controles_groq.json")), 36)
            for file in folder.iterdir():
                self.assertNotIn("test-secret-placeholder", file.read_text(encoding="utf8"))

    def test_api_error(self):
        with patch.dict(os.environ, VSM_API_URL=URL, VSM_API_KEY="fake"), patch("extraction_globale.build_opener") as make:
            make.return_value.open.side_effect = HTTPError(URL, 429, "oops", {}, None)
            with self.assertRaisesRegex(RuntimeError, "Groq HTTP 429"):
                request_meeting([{"text": "Test"}], MODEL, "api")
            make.return_value.open.assert_called_once()

    def test_length_retry_and_diagnostic(self):
        def reply(finish, content):
            choice = {"finish_reason": finish, "message": {"content": content, "reasoning": "excluded"}}
            return io.BytesIO(json.dumps({"choices": [choice], "usage": {"completion_tokens": 5200}}).encode())
        with TemporaryDirectory() as tmp, patch("extraction_globale.build_opener") as make:
            folder = Path(tmp) / "run"
            make.return_value.open.side_effect = [reply("length", '{"faits":['), reply("stop", '{"faits":[]}')]
            benchmark("mock-secret", folder)
            self.assertEqual(make.return_value.open.call_count, 2)
            self.assertEqual(read(folder / "reponse_groq_1.json")["finish_reason"], "length")
            self.assertEqual(read(folder / "reponse_groq_2.json")["content"], '{"faits":[]}')
            self.assertNotIn("excluded", (folder / "reponse_groq_1.json").read_text(encoding="utf8"))

    def test_incomplete_output_never_gets_scored(self):
        choice = {"finish_reason": "length", "message": {"content": '{"faits":['}}
        with TemporaryDirectory() as tmp, patch("extraction_globale.build_opener") as make:
            folder = Path(tmp) / "run"
            make.return_value.open.side_effect = [io.BytesIO(json.dumps({"choices":[choice]}).encode()) for _ in range(2)]
            with self.assertRaisesRegex(RuntimeError, "tronquée"):
                benchmark("mock-secret", folder)
            self.assertFalse((folder / "resultats.txt").exists())
            self.assertTrue((folder / "reponse_groq_2.json").exists())

    def test_format_error_retries_same_model_and_transcript(self):
        failure = {"error": {"code": "json_validate_failed", "failed_generation": "discarded"}}
        answer = {"choices": [{"message": {"content": '```json\n{"faits":[]}\n```'}, "finish_reason": "stop"}]}
        with patch.dict(os.environ, VSM_API_URL=URL, VSM_API_KEY="fake"), patch("extraction_globale.build_opener") as make:
            make.return_value.open.side_effect = [
                HTTPError(URL, 400, "Bad Request", {}, io.BytesIO(json.dumps(failure).encode())),
                io.BytesIO(json.dumps(answer).encode())]
            self.assertEqual(request_meeting([{"text":"Test"}], MODEL, "api"), [])
            first, second = [json.loads(c.args[0].data) for c in make.return_value.open.call_args_list]
            self.assertEqual(first["model"], second["model"])
            self.assertEqual(first["messages"][1], second["messages"][1])
            self.assertNotIn("response_format", second)

    def test_provider_error_preserves_diagnostic_but_no_secrets(self):
        failure = {"error": {"code":"model_not_found", "message":"unknown model gsk_sensitive123",
                             "failed_generation": "discarded"}}
        with TemporaryDirectory() as tmp, patch("extraction_globale.build_opener") as make:
            folder = Path(tmp) / "result"
            make.return_value.open.side_effect = HTTPError(
                URL, 400, "Bad Request", {}, io.BytesIO(json.dumps(failure).encode()))
            with self.assertRaisesRegex(RuntimeError, "model_not_found"):
                benchmark("some-secret", folder)
            make.return_value.open.assert_called_once()
            message = (folder / "erreur.txt").read_text(encoding="utf8")
            self.assertIn("unknown model", message)
            for value in ("some-secret", "gsk_sensitive123", "discarded"):
                self.assertNotIn(value, message)

    def test_failure_keeps_only_sanitized_error(self):
        with TemporaryDirectory() as tmp, patch("extraction_globale.build_opener") as make:
            folder = Path(tmp) / "result"
            make.return_value.open.side_effect = HTTPError(URL, 401, "secret-placeholder", {}, None)
            with self.assertRaisesRegex(RuntimeError, "Groq HTTP 401"):
                benchmark("secret-placeholder", folder)
            error = (folder / "erreur.txt").read_text(encoding="utf8")
            self.assertIn("401", error)
            self.assertNotIn("secret-placeholder", error)
            self.assertFalse((folder / "resultats.txt").exists())
