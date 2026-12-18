import io
import os
import json
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import serveur


class PortalTest(unittest.TestCase):
    def test_demo_opens_without_audio_and_keeps_existing_revision(self):
        admin = self.login("admin")
        job_id = serveur.create_demo("admin")
        url = f"/api/jobs/{job_id}"
        status, _, draft = self.request("GET", url, cookie=admin)
        self.assertEqual(status, 200)
        self.assertEqual(draft["state"], "brouillon")
        self.assertIsNone(draft["audio_url"])
        self.assertEqual(self.request("GET", f"/carte/{job_id}", cookie=admin)[0], 200)
        draft["project"]["nom"] = "Carte corrigée"
        status, _, _ = self.request("POST", url, {
            "project": draft["project"], "revision": draft["revision"], "approved": False,
        }, admin)
        self.assertEqual(status, 200)
        self.assertEqual(serveur.create_demo("admin"), job_id)
        _, _, saved = self.request("GET", url, cookie=admin)
        self.assertEqual(saved["project"]["nom"], "Carte corrigée")

    def test_local_selection_overrides_groq_and_api_environment(self):
        admin = self.login("admin")
        url = "/api/jobs?name=local.wav&engine="
        with patch.object(serveur, "GROQ_KEY", "fake-key"), patch.dict(os.environ, VSM_EXTRACTION_ENGINE="api"), \
                patch("serveur.extract_meeting") as remote, patch("serveur.extract_qwen", return_value=({"etapes":[]}, [])) as local:
            self.assertEqual(self.request("POST", url+"inconnu", b"audio", admin)[0], 400)
            self.assertEqual(self.request("POST", url+"qwen", b"audio", admin)[0], 201)
            serveur.process_one(lambda *args: {"segments":[{"text":"Bonjour.", "start":0}]})
            remote.assert_not_called()
            local.assert_called_once()
            self.assertEqual(local.call_args.args[1], "qwen3:4b-instruct")
            self.assertEqual(self.request("GET", "/api/jobs", cookie=admin)[2][0]["model_used"], "Qwen")

    def test_groq_failure_reuses_same_transcript_and_reports_fallback(self):
        admin = self.login("admin")
        with patch.object(serveur, "GROQ_KEY", "fake-key"), patch.object(serveur, "GROQ_OFFLINE", False), \
                patch("extraction_globale.build_opener") as make, patch("serveur.extract_qwen", return_value=({"etapes":[]}, [])) as local:
            make.return_value.open.side_effect = ConnectionResetError()
            _, _, job = self.request("POST", "/api/jobs?engine=groq&name=meeting.wav&allow_guesses=1", b"audio", admin)
            with patch("serveur.transcribe", return_value={"segments":[{"text":"Bonjour.", "start":0}]}) as audio:
                serveur.process_one(audio)
                audio.assert_called_once()
            make.return_value.open.assert_called_once()
            local.assert_called_once()
            self.assertTrue(local.call_args.kwargs["allow_guesses"])
            self.assertEqual(local.call_args.args[0]["segments"][0]["text"], "Bonjour.")
            status = self.request("GET", "/api/jobs", cookie=admin)[2][0]
            self.assertEqual(status["state"], "brouillon")
            self.assertIn("Qwen", status["model_used"])
            result = self.request("GET", "/api/jobs/"+job["id"], cookie=admin)[2]
            self.assertIn("Qwen", result["notes"][0])
            self.assertTrue(self.request("GET", "/api/me", cookie=admin)[2]["groq_offline"])

    def test_offline_start_without_prompt_or_with_configured_key(self):
        with patch.object(serveur, "GROQ_OFFLINE", False), patch.dict(os.environ, GROQ_API_KEY=""), \
                patch("serveur.socket.create_connection", side_effect=OSError()), patch("serveur.getpass.getpass") as prompt:
            self.assertIsNone(serveur.connect_groq())
            prompt.assert_not_called()
            self.assertTrue(serveur.GROQ_OFFLINE)
            with patch.dict(os.environ, GROQ_API_KEY="mock-key"), patch("serveur.request_meeting", side_effect=serveur.GroqConnectionError()):
                self.assertEqual(serveur.connect_groq(), "mock-key")
                self.assertTrue(serveur.GROQ_OFFLINE)

    def test_groq_auth_error_is_not_a_network_outage(self):
        from extraction_globale import GroqError
        with patch.object(serveur, "GROQ_KEY", "mock-key"), patch("serveur.extract_qwen") as local, \
                patch("serveur.extract_meeting", side_effect=GroqError(401, "Clé refusée")):
            with self.assertRaisesRegex(GroqError, "401"):
                serveur.extract_job({}, {"engine":"groq"}, serveur.DATA, "job")
            local.assert_not_called()

    def test_groq_upload_reaches_draft_without_leaking_key(self):
        admin = self.login("admin")
        sentence = "Le montage a un cycle de 35 secondes."
        fact = dict(champ="cycle_s", valeur=35, etape="montage", unite="secondes",
                    statut="actuel", sources=[1], preuve=sentence)
        message = {"content": json.dumps({"faits": [fact]})}
        response = {"choices": [{"message": message, "finish_reason": "stop"}]}
        url = "/api/jobs?name=private.wav"
        self.assertEqual(self.request("POST", url+"&engine=groq", b"audio", admin)[0], 409)
        with patch.object(serveur, "GROQ_KEY", "fake-server-key"), patch("extraction_globale.build_opener") as make:
            me = self.request("GET", "/api/me", cookie=admin)[2]
            self.assertTrue(me["groq"])
            self.assertNotIn("fake-server-key", str(me))
            self.assertEqual(self.request("POST", url, b"audio", admin)[0], 409)
            status, _, job = self.request("POST", url+"&engine=groq", b"audio", admin)
            self.assertEqual(status, 201)
            make.return_value.open.return_value = io.BytesIO(json.dumps(response).encode())
            with patch.dict(os.environ, VSM_API_URL="https://example.invalid"):
                serveur.process_one(lambda *args: {"segments": [{"text": sentence, "start": 0, "end": 2}]})
            req = make.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url, "https://api.groq.com/openai/v1/chat/completions")
            self.assertEqual(req.get_header("Authorization"), "Bearer fake-server-key")
            self.assertNotIn(b"private.wav", req.data)
            self.assertNotIn(b"fake-server-key", req.data)
            draft = self.request("GET", "/api/jobs/"+job["id"], cookie=admin)[2]
            self.assertEqual(draft["state"], "brouillon")
            self.assertEqual(draft["project"]["etapes"][0]["cycle_s"], 35)
            for path in serveur.DATA.rglob("*"):
                if path.is_file():
                    self.assertNotIn(b"fake-server-key", path.read_bytes())

    def test_groq_mode_never_sends_preexisting_local_jobs(self):
        admin = self.login("admin")
        self.request("POST", "/api/jobs?name=local.wav", b"audio", admin)
        with patch.object(serveur, "GROQ_KEY", "fake-server-key"), patch("serveur.extract_meeting") as remote:
            serveur.process_one(lambda *args: {"segments": [{"text": "Bonjour.", "start": 0, "end": 2}]})
            remote.assert_not_called()

    def test_groq_startup_checks_access_on_synthetic_data(self):
        with patch.dict(os.environ, GROQ_API_KEY=" mock-key "), patch("serveur.request_meeting") as check:
            self.assertEqual(serveur.connect_groq(), "mock-key")
            check.assert_called_once()
            self.assertEqual(check.call_args.kwargs["groq_key"], "mock-key")
            self.assertEqual(len(check.call_args.args[0]), 1)

    def test_transcribe_reads_output_for_the_actual_audio_filename(self):
        folder = serveur.DATA / "external-audio"
        folder.mkdir()
        source = folder / "reunion.wav"
        source.write_bytes(b"audio")
        expected = {"segments": [{"text": "Bonjour."}]}
        def fake_run(command, **kwargs):
            (folder / "reunion.json").write_text(json.dumps(expected), encoding="utf-8")
            return subprocess.CompletedProcess(command, 0)
        with patch("serveur.subprocess.run", side_effect=fake_run):
            self.assertEqual(serveur.transcribe({"quality": "rapide"}, source, folder), expected)

    def setUp(self):
        environment = patch.dict(os.environ, {"VSM_OLLAMA_MODEL": ""})
        environment.start()
        self.addCleanup(environment.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        location = patch.object(serveur, "DATA", Path(temp.name))
        location.start()
        self.addCleanup(location.stop)
        serveur.initialize()
        self.password = "un mot de passe de test"
        serveur.create_user("admin", self.password, "admin")

    def request(self, method, path, data=None, cookie="", **changes):
        payload = data if isinstance(data, bytes) else json.dumps(data or {}).encode()
        uri, _, query = path.partition("?")
        env = {"PATH_INFO":uri, "QUERY_STRING":query, "REQUEST_METHOD":method,
               "HTTP_HOST":"127.0.0.1:8000", "HTTP_COOKIE":cookie, "HTTP_X_ATELIER_REQUEST":"1",
               "CONTENT_TYPE":"application/json", "CONTENT_LENGTH":str(len(payload)),
               "wsgi.input":io.BytesIO(payload), **changes}
        captured = []
        content = b"".join(serveur.application(env, lambda code, headers: captured.extend((code, dict(headers)))))
        return int(captured[0][:3]), captured[1], json.loads(content) if content.startswith((b"{",b"[")) else content

    def login(self, name):
        status, headers, _ = self.request("POST", "/api/login", {"login":name, "password":self.password})
        self.assertEqual(status, 200)
        return headers["Set-Cookie"].split(";")[0]

    def test_roles(self):
        admin = self.login("admin")
        for name, role in [("lina","analyste"),("omar","lecteur")]:
            self.assertEqual(self.request("POST", "/api/users", {"login":name, "role":role, "password":self.password}, admin)[0], 201)
        reader = self.login("omar")
        self.assertEqual(self.request("GET","/api/jobs")[0],401)
        self.assertEqual(self.request("POST","/api/jobs",cookie=reader)[0],403)
        self.assertEqual(self.request("POST","/api/users",cookie=self.login("lina"))[0],403)
        self.assertEqual(self.request("POST","/api/logout",cookie=reader, HTTP_ORIGIN="https://example.invalid")[0],403)
        self.assertEqual(self.request("POST","/api/logout",cookie=reader)[0],200)
        self.assertEqual(self.request("GET","/api/me",cookie=reader)[0],401)

    def test_analysis_preferences_are_private_validated_and_snapshotted(self):
        admin = self.login('admin')
        serveur.create_user('other', self.password, 'analyste')
        other = self.login('other')
        prefs = {'quality': 'precision', 'speakers': '1', 'vocabulary': 'Acier Ouest, C54', 'repair_gaps': False}
        self.assertEqual(self.request('POST', '/api/preferences', prefs)[0], 401)
        self.assertEqual(self.request('POST', '/api/preferences', prefs, admin)[0], 200)
        self.assertEqual(self.request('GET', '/api/preferences', cookie=admin)[2], prefs)
        self.assertEqual(self.request('GET', '/api/preferences', cookie=other)[2]['vocabulary'], '')
        self.assertEqual(self.request('POST', '/api/preferences', {**prefs, 'speakers': []}, admin)[0], 400)
        self.assertEqual(self.request('POST', '/api/preferences', {**prefs, 'vocabulary': 'x'*1001}, admin)[0], 400)
        status, _, uploaded = self.request('POST', '/api/jobs?name=test.wav&title=Atelier+C54', b'audio', admin)
        self.assertEqual(status, 201)
        with serveur.database() as db:
            job = db.execute('SELECT * FROM jobs WHERE id=?', (uploaded['id'],)).fetchone()
        self.assertEqual(json.loads(job['options']), prefs)
        self.assertEqual(job['title'], 'Atelier C54')
        def fake_run(command, **kwargs):
            self.assertEqual(command[command.index('--num-speakers')+1], '1')
            self.assertEqual(command[command.index('--initial-prompt')+1], 'Acier Ouest, C54')
            self.assertIn('--no-repair-gaps', command)
            (serveur.DATA / uploaded['id'] / 'source.json').write_text('{}', encoding='utf-8')
            return subprocess.CompletedProcess(command, 0)
        folder = serveur.DATA / uploaded['id']
        with patch('serveur.subprocess.run', side_effect=fake_run):
            serveur.transcribe(job, folder / 'source.wav', folder)
        self.assertEqual(self.request('GET', '/api/users', cookie=other)[0], 403)
        self.assertEqual(self.request('GET', '/api/users', cookie=admin)[0], 200)

    def test_upload_to_publication(self):
        serveur.create_user("a1", self.password, "analyste")
        serveur.create_user("a2", self.password, "analyste")
        analyst, colleague = self.login("a1"), self.login("a2")
        audio = io.BytesIO()
        with wave.open(audio, "wb") as output:
            output.setparams((1, 2, 16000, 0, "NONE", ""))
            output.writeframes(bytes(32000))
        status, _, result = self.request("POST","/api/jobs?name=reunion.wav&quality=precision",audio.getvalue(),analyst)
        self.assertEqual(status,201)
        url = "/api/jobs/" + result["id"]
        self.assertEqual(self.request("GET",url,cookie=colleague)[0],404)
        run = subprocess.run

        def use_saved_recognition(command, **kwargs):
            self.assertEqual(command[command.index("--model")+1],"large-v3")
            self.assertEqual(command[command.index("--beam-size")+1],"5")
            cached = serveur.DATA / "speech.json"
            phrase = " L’assemblage prend quatre minutes par pompe."
            cached.write_text(json.dumps({"source_file":"source.wav", "language":"fr",
                "speaker_turns":[{"speaker":"SPEAKER_00","start":0,"end":1}],
                "segments":[{"words":[{"start":0,"end":1,"text":phrase}]}]}), encoding="utf-8")
            return run([*command, "--reuse-results", str(cached), "--no-align-words"], **kwargs)

        with patch.object(serveur.subprocess, "run", side_effect=use_saved_recognition):
            self.assertTrue(serveur.process_one())
        job = self.request("GET",url,cookie=analyst)[2]
        self.assertEqual(job["state"],"brouillon")
        artifacts = serveur.DATA / url.rsplit("/", 1)[-1]
        self.assertTrue((artifacts / "transcript.json").exists())
        self.assertTrue((artifacts / "extraction.json").exists())
        self.assertTrue((artifacts / "source.wav").exists())
        self.assertEqual(self.request('GET', url + '/audio', cookie=analyst, HTTP_RANGE='bytes=0-9')[0], 206)
        self.assertIn("SPEAKER_00",job["transcript"])
        project = job["project"]
        self.assertEqual(project["etapes"][0]["cycle_s"],240)
        self.assertEqual(self.request('POST', url, {"project":project,"approved":True,"revision":0}, analyst)[0], 400)
        decisions = [{'id': item['id'], 'status': 'unknown'} for item in job['verification']['issues']]
        update = {"project":project,"approved":True,"revision":0, 'decisions': decisions}
        self.assertEqual(self.request("POST",url,update,analyst)[0],200)
        self.assertEqual(self.request("POST",url,update,analyst)[0],409)
        published = self.request("GET",url,cookie=colleague)[2]
        self.assertFalse(published["editable"])
        self.assertFalse(published["transcript"])
        self.assertEqual(published['verification'], {})
        self.assertEqual(published['corrections'], [])
        self.assertEqual(self.request('GET', url + '/audio', cookie=colleague)[0], 403)
        self.assertEqual(self.request("POST",url,update,colleague)[0],403)
        serveur.create_user("r1", self.password, "lecteur")
        reader = self.login("r1")
        self.assertEqual(self.request("GET",url,cookie=reader)[2]["state"],"valide")
        update.update(approved=False,revision=1)
        self.assertEqual(self.request("POST",url,update,analyst)[0],200)
        self.assertEqual(self.request("GET",url,cookie=reader)[0],404)

    def test_failed_recording_can_be_retried(self):
        admin = self.login("admin")
        _, _, job = self.request("POST","/api/jobs?name=test.wav&quality=rapide",b"audio",admin)
        url = "/api/jobs/" + job["id"]
        def fail(*args):
            raise RuntimeError("Modèle indisponible")
        serveur.process_one(fail)
        self.assertEqual(self.request("GET",url,cookie=admin)[2]["state"],"erreur")
        self.assertEqual(self.request("POST",url+"/retry",cookie=admin)[0],200)
        def free_speech(*args):
            return {"speaker_segments":[{"text":"Bonjour à tous.","start":0,"end":2}]}
        serveur.process_one(free_speech)
        draft = self.request("GET",url,cookie=admin)[2]
        self.assertEqual(draft["project"]["etapes"],[])
        self.assertIn("Bonjour",draft["transcript"])
        self.assertTrue(draft["notes"])

    def test_corrected_transcript_is_private_and_creates_distinct_draft(self):
        admin = self.login("admin")
        serveur.create_user("reader", self.password, "lecteur")
        reader = self.login("reader")
        _, _, job = self.request("POST","/api/jobs?name=audio.wav",b"recording",admin)
        url="/api/jobs/"+job["id"]
        row={"text":"Le montage dure 30 secondes.","start":1.5,"end":6,"speaker":"SPEAKER_00"}
        def fake_extract(t, diagnostics, **kw):
            from extraction_structuree import empty_project
            p=empty_project(t)
            p["etapes"]=[dict(id="m",nom="Montage",acteur="",stock_avant=None,attente_avant_min=None,
                              transfert="Transfert",cycle_s=int(t["segments"][0]["text"].split()[3]),va_s=None)]
            diagnostics.write_text(json.dumps({"project":p}),encoding="utf8")
            return p,[]
        with patch("serveur.extract",side_effect=fake_extract):
            serveur.process_one(lambda *a: {"segments":[row],"speaker_segments":[row]})
            saved=self.request("GET",url,cookie=admin)[2]
            saved["project"]["etapes"][0]["acteur"]="Fatima"
            self.assertEqual(self.request("POST",url,{"project":saved["project"],"approved":False,"revision":0},admin)[0],200)
            log=self.request("GET",url,cookie=admin)[2]["corrections"]
            self.assertEqual(log[0]["changes"][0]["after"], "Fatima")
            self.assertNotEqual(self.request("GET",url+"/transcript",cookie=reader)[0],200)
            self.assertEqual(self.request("GET",url+"/transcript",cookie=admin)[2][0]["start"],1.5)
            changes={"texts":["Le montage dure 48 secondes."],"revision":1}
            self.assertEqual(self.request("POST",url+"/transcript",dict(changes,revision=0),admin)[0],409)
            code,_,copy=self.request("POST",url+"/transcript",changes,admin)
            self.assertEqual(code,201)
            serveur.process_one(lambda *a: self.fail("Audio was decoded twice"))
            second=self.request("GET","/api/jobs/"+copy["id"],cookie=admin)[2]
            self.assertEqual(second["project"]["etapes"][0]["cycle_s"],48)
            self.assertEqual(second["project"]["etapes"][0]["acteur"],"Fatima")
            self.assertIn("30 secondes",self.request("GET",url,cookie=admin)[2]["transcript"])
            with serveur.database() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM corrections").fetchone()[0],1)

    def test_extraction_failure_preserves_recording_and_transcript_for_retry(self):
        admin = self.login("admin")
        _, _, job = self.request("POST", "/api/jobs?name=test.wav&quality=rapide", b"audio", admin)
        def transcript(*args):
            return {"segments": [{"text": "Au montage, cycle 40 secondes.", "start": 0, "end": 2}]}
        with patch("serveur.extract", side_effect=RuntimeError("Extraction incomplète")):
            serveur.process_one(transcript)
        folder = serveur.DATA / job["id"]
        self.assertTrue((folder / "source.wav").exists())
        self.assertTrue((folder / "transcript.json").exists())
        self.assertEqual(self.request("GET", "/api/jobs/" + job["id"], cookie=admin)[2]["state"], "erreur")
        self.assertEqual(self.request("POST", "/api/jobs/" + job["id"] + "/retry", cookie=admin)[0], 200)

    def test_partial_extraction_remains_an_editable_reviewable_draft(self):
        from extraction_structuree import empty_project
        admin = self.login('admin')
        _, _, job = self.request('POST', '/api/jobs?name=partiel.wav&quality=rapide', b'audio', admin)
        def partial(transcript, diagnostics, **kwargs):
            project = empty_project(transcript)
            diagnostics.write_text(json.dumps({'project': project, 'notes': ['Bloc interrompu'], 'mode': 'llm_partial'}), encoding='utf-8')
            raise RuntimeError('Analyse interrompue')
        with patch('serveur.extract', side_effect=partial):
            serveur.process_one(lambda *args: {'segments': [{'text': 'Bonjour.', 'start': 0, 'end': 2}]})
        result = self.request('GET', '/api/jobs/' + job['id'], cookie=admin)[2]
        self.assertEqual(result['state'], 'brouillon')
        self.assertTrue(any(i['id'] == 'analyse-partielle' for i in result['verification']['issues']))
        self.assertTrue(result['audio_url'])


if __name__ == "__main__":
    unittest.main()
