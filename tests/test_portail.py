import io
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
    def setUp(self):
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
        self.assertIn("SPEAKER_00",job["transcript"])
        project = job["project"]
        self.assertEqual(project["etapes"][0]["cycle_s"],240)
        project["sortie"]["transfert"] = "Transfert"
        update = {"project":project,"approved":True,"revision":0}
        self.assertEqual(self.request("POST",url,update,analyst)[0],200)
        self.assertEqual(self.request("POST",url,update,analyst)[0],409)
        published = self.request("GET",url,cookie=colleague)[2]
        self.assertFalse(published["editable"])
        self.assertFalse(published["transcript"])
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


if __name__ == "__main__":
    unittest.main()
