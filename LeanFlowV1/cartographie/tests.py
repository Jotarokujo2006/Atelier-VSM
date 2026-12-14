import io
import json
import subprocess
import tempfile
import wave
from pathlib import Path
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from . import traitement
from .models import Cartographie, Utilisateur

MOT_DE_PASSE = "un mot de passe de test"


def wav():
    audio = io.BytesIO()
    with wave.open(audio, "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", ""))
        output.writeframes(bytes(32000))
    return audio.getvalue()


class PortailTest(TestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        reglage = override_settings(MEDIA_ROOT=Path(dossier.name))
        reglage.enable()
        self.addCleanup(reglage.disable)
        self.dossier = Path(dossier.name)
        for nom, role in [("admin", "admin"), ("a1", "analyste"), ("a2", "analyste"), ("r1", "lecteur")]:
            Utilisateur.objects.create_user(nom, password=MOT_DE_PASSE, role=role)

    def connecter(self, nom):
        self.client.logout()
        self.assertTrue(self.client.login(username=nom, password=MOT_DE_PASSE))

    def deposer(self, nom="reunion.wav", qualite="precision", contenu=None):
        fichier = SimpleUploadedFile(nom, contenu if contenu is not None else wav())
        return self.client.post(reverse("projets"), {"audio": fichier, "qualite": qualite})

    def api(self, carte, data=None):
        url = reverse("api_carte", args=[carte.pk])
        if data is None:
            return self.client.get(url)
        return self.client.post(url, json.dumps(data), content_type="application/json")

    def test_roles_et_connexion(self):
        self.assertRedirects(self.client.get(reverse("projets")), reverse("connexion") + "?next=/")
        self.assertEqual(self.client.get(reverse("api_etats")).status_code, 401)
        self.connecter("r1")
        self.assertEqual(self.deposer().status_code, 403)
        self.assertEqual(self.client.post(reverse("parametres"), {"compte": "1", "username": "x", "role": "admin",
                                                                  "password1": MOT_DE_PASSE, "password2": MOT_DE_PASSE}).status_code, 403)
        self.connecter("admin")
        self.client.post(reverse("parametres"), {"compte": "1", "username": "lina", "role": "analyste",
                                                 "password1": MOT_DE_PASSE, "password2": MOT_DE_PASSE})
        lina = Utilisateur.objects.get(username="lina")
        self.assertEqual(lina.role, "analyste")
        self.assertFalse(lina.is_staff)
        self.assertTrue(Utilisateur.objects.get(username="admin").is_staff)
        self.client.post(reverse("deconnexion"))
        self.assertEqual(self.client.get(reverse("api_etats")).status_code, 401)

    def test_inscription_donne_le_role_lecteur(self):
        self.client.post(reverse("inscription"), {"username": "omar", "password1": MOT_DE_PASSE, "password2": MOT_DE_PASSE})
        self.assertEqual(Utilisateur.objects.get(username="omar").role, "lecteur")

    def test_csrf_exige_pour_l_api(self):
        self.connecter("a1")
        self.deposer()
        carte = Cartographie.objects.get()
        client = self.client_class(enforce_csrf_checks=True)
        client.force_login(Utilisateur.objects.get(username="a1"))
        reponse = client.post(reverse("api_carte", args=[carte.pk]), "{}", content_type="application/json")
        self.assertEqual(reponse.status_code, 403)

    def test_format_refuse(self):
        self.connecter("a1")
        reponse = self.deposer(nom="notes.txt")
        self.assertContains(reponse, "Format non pris en charge")
        self.assertFalse(Cartographie.objects.exists())

    def test_depot_jusqu_a_publication(self):
        self.connecter("a1")
        self.assertRedirects(self.deposer(), reverse("projets"))
        carte = Cartographie.objects.get()
        self.assertTrue(Path(carte.audio.path).name.startswith("source"))
        self.connecter("a2")
        self.assertEqual(self.api(carte).status_code, 404)
        run = subprocess.run
        cache = self.dossier / "speech.json"

        def reconnaissance_enregistree(command, **kwargs):
            self.assertEqual(command[command.index("--model") + 1], "large-v3")
            self.assertEqual(command[command.index("--beam-size") + 1], "5")
            phrase = " L’assemblage prend quatre minutes par pompe."
            cache.write_text(json.dumps({"source_file": "source.wav", "language": "fr",
                                         "speaker_turns": [{"speaker": "SPEAKER_00", "start": 0, "end": 1}],
                                         "segments": [{"words": [{"start": 0, "end": 1, "text": phrase}]}]}), encoding="utf-8")
            return run([*command, "--reuse-results", str(cache), "--no-align-words"], **kwargs)

        with patch.object(traitement.subprocess, "run", side_effect=reconnaissance_enregistree):
            self.assertTrue(traitement.traiter_suivant())
        carte.refresh_from_db()
        self.assertFalse(carte.audio)
        self.connecter("a1")
        job = self.api(carte).json()
        self.assertEqual(job["state"], "brouillon")
        self.assertIn("SPEAKER_00", job["transcript"])
        projet = job["project"]
        self.assertEqual(projet["etapes"][0]["cycle_s"], 240)
        self.assertContains(self.client.get(reverse("carte", args=[carte.pk])), f'data-carte="{carte.pk}"')
        maj = {"project": projet, "approved": True, "revision": 0}
        self.assertEqual(self.api(carte, maj).status_code, 200)
        self.assertEqual(self.api(carte, maj).status_code, 409)
        self.connecter("a2")
        publiee = self.api(carte).json()
        self.assertFalse(publiee["editable"])
        self.assertFalse(publiee["transcript"])
        self.assertEqual(self.api(carte, maj).status_code, 403)
        self.connecter("r1")
        self.assertEqual(self.api(carte).json()["state"], "valide")
        self.assertContains(self.client.get(reverse("projets")), carte.titre)
        self.connecter("a1")
        maj.update(approved=False, revision=1)
        self.assertEqual(self.api(carte, maj).status_code, 200)
        self.connecter("r1")
        self.assertEqual(self.api(carte).status_code, 404)

    def test_echec_puis_relance_puis_suppression(self):
        self.connecter("admin")
        self.deposer(nom="test.wav", qualite="rapide", contenu=b"audio")
        carte = Cartographie.objects.get()

        def echec(*args):
            raise RuntimeError("Modèle indisponible")
        traitement.traiter_suivant(echec)
        carte.refresh_from_db()
        self.assertEqual((carte.etat, carte.erreur), ("erreur", "Modèle indisponible"))
        self.assertContains(self.client.get(reverse("projets") + "?etat=erreur"), "Modèle indisponible")
        self.client.post(reverse("relancer", args=[carte.pk]))
        carte.refresh_from_db()
        self.assertEqual(carte.etat, "attente")

        def parole_libre(*args):
            return {"speaker_segments": [{"text": "Bonjour à tous.", "start": 0, "end": 2}]}
        traitement.traiter_suivant(parole_libre)
        brouillon = self.api(carte).json()
        self.assertEqual(brouillon["project"]["etapes"], [])
        self.assertIn("Bonjour", brouillon["transcript"])
        self.assertTrue(brouillon["notes"])
        self.connecter("a1")
        self.client.post(reverse("supprimer", args=[carte.pk]))
        self.assertTrue(Cartographie.objects.exists())
        self.connecter("admin")
        self.client.post(reverse("supprimer", args=[carte.pk]))
        self.assertFalse(Cartographie.objects.exists())
        self.assertEqual(list(self.dossier.iterdir()), [])

    def test_carte_supprimee_pendant_la_transcription_ne_revient_pas(self):
        self.connecter("admin")
        self.deposer(nom="test.wav", qualite="rapide", contenu=b"audio")
        carte = Cartographie.objects.get()

        def supprimee_entre_temps(*args):
            self.client.post(reverse("supprimer", args=[carte.pk]))
            self.assertTrue(Cartographie.objects.exists(), "la vue doit refuser pendant la transcription")
            Cartographie.objects.all().delete()  # la course : supprimée juste avant le passage en transcription
            return {"speaker_segments": [{"text": "Bonjour.", "start": 0, "end": 1}]}
        traitement.traiter_suivant(supprimee_entre_temps)
        self.assertFalse(Cartographie.objects.exists())

    def test_projet_invalide_refuse(self):
        self.connecter("a1")
        self.deposer()
        carte = Cartographie.objects.get()
        carte.etat, carte.projet = "brouillon", {"version": 1, "etapes": []}
        carte.save()
        self.assertEqual(self.api(carte, {"project": {"version": 2}, "approved": False, "revision": 0}).status_code, 400)
        self.assertEqual(self.api(carte, {"approved": "oui", "revision": 0}).status_code, 400)
