"""File de transcription : un seul traitement à la fois, dans un fil d'exécution du serveur."""
import json
import math
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from django.conf import settings
from django.db import close_old_connections
from django.utils import timezone

from extraction_vsm import extract

from .models import Cartographie

QUALITES = {"rapide": ("small", 1), "equilibree": ("medium", 3), "precision": ("large-v3", 5)}
reveil = threading.Event()


def transcribe(job, source, work):
    model, beam = QUALITES[job["quality"]]
    executable = os.environ.get("VSM_AUDIO_PYTHON", sys.executable)
    command = [executable, str(settings.BASE_DIR / "audio/transcribe.py"), str(source),
               "--model", model, "--beam-size", str(beam), "--output-dir", str(work),
               "--cache-dir", str(settings.DATA / "cache"), "--whisper-device", os.environ.get("VSM_WHISPER_DEVICE", "cpu"),
               "--diarization-device", os.environ.get("VSM_DIARIZATION_DEVICE", "auto")]
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    with (work / "traitement.log").open("wb") as log:
        run = subprocess.run(command, cwd=settings.BASE_DIR, stdout=log, stderr=subprocess.STDOUT, env=env, timeout=6 * 3600)
    if run.returncode:
        with (work / "traitement.log").open("rb") as log:
            log.seek(max(0, log.seek(0, os.SEEK_END) - 8192))
            brut = log.read().decode("utf-8", "replace")
        detail = brut.lower()
        derniere = next((l.strip() for l in reversed(brut.splitlines()) if l.strip()), "aucune sortie")[-300:]
        if "no module named" in detail:
            raise RuntimeError("Dépendances audio manquantes. Installer audio/requirements.txt dans l’environnement du transcripteur.")
        if "401" in detail or "403" in detail or "gated" in detail:
            raise RuntimeError("Accès au modèle refusé. Vérifier HF_TOKEN et accepter les conditions du modèle Pyannote.")
        if "out of memory" in detail:
            raise RuntimeError("Mémoire insuffisante. Créer un traitement avec une qualité plus légère.")
        raise RuntimeError(f"Transcription impossible (code {run.returncode}) : {derniere}")
    return json.loads((work / "source.json").read_text(encoding="utf-8"))


def traiter_suivant(engine=transcribe):
    """Traite la plus ancienne cartographie en attente. Renvoie False s'il n'y en a aucune."""
    while True:
        carte = Cartographie.objects.filter(etat=Cartographie.Etat.ATTENTE).order_by("cree").first()
        if not carte:
            return False
        # La mise à jour conditionnelle évite qu'un second fil prenne la même carte.
        if Cartographie.objects.filter(pk=carte.pk, etat=Cartographie.Etat.ATTENTE).update(etat=Cartographie.Etat.TRANSCRIPTION):
            break
    en_cours = Cartographie.objects.filter(pk=carte.pk, etat=Cartographie.Etat.TRANSCRIPTION)
    try:
        source = Path(carte.audio.path)
        with tempfile.TemporaryDirectory(dir=source.parent) as temp:
            transcript = engine({"quality": carte.qualite}, source, Path(temp))
        transcript["source_file"] = carte.nom
        try:
            projet, notes = extract(transcript)
        except ValueError as exc:
            projet = {"version": 1, "nom": Path(carte.nom).stem, "etapes": []}
            notes = [str(exc), "Compléter les étapes à partir de la transcription."]
        notes.extend(transcript.get("quality_warnings") or [])
        lignes = []
        for segment in transcript.get("speaker_segments") or transcript.get("segments", []):
            speaker = segment.get("speaker") or "Intervenant"
            flag = " [incertain]" if segment.get("overlap") or segment.get("uncertain") else ""
            lignes.append(f"[{segment['start']:.1f} s] {speaker}{flag} · {segment['text']}")
        # update() plutôt que save() : une carte supprimée entre-temps ne doit pas être recréée.
        if en_cours.update(projet=projet, notes=notes, transcription="\n".join(lignes),
                           etat=Cartographie.Etat.BROUILLON, erreur="", modifie=timezone.now()):
            carte.supprimer_audio()
            Cartographie.objects.filter(pk=carte.pk).update(audio="")
    except Exception as exc:
        en_cours.update(etat=Cartographie.Etat.ERREUR, modifie=timezone.now(),
                        erreur=str(exc) if isinstance(exc, RuntimeError) else "Traitement interrompu. Vérifier l’installation audio et réessayer.")
    return True


def boucle():
    while True:
        close_old_connections()
        if not traiter_suivant():
            reveil.wait(3)
            reveil.clear()


def demarrer_file():
    Cartographie.objects.filter(etat=Cartographie.Etat.TRANSCRIPTION).update(etat=Cartographie.Etat.ATTENTE)
    threading.Thread(target=boucle, name="transcription", daemon=True).start()


class ProjetInvalide(ValueError):
    pass


def verifier_projet(p, approuve):
    if not isinstance(p, dict) or p.get("version") != 1 or not isinstance(p.get("etapes"), list):
        raise ProjetInvalide("Format du projet invalide.")

    def texte(value):
        return isinstance(value, str)

    def mesure(value):
        return value is None or (type(value) in (int, float) and math.isfinite(value) and value >= 0)

    for key in ("nom", "fournisseur", "client", "pilotage"):
        if not texte(p.get(key)):
            raise ProjetInvalide("Champ texte invalide.")
    roles = {"fournisseur", "pilotage", "client"}
    ids = set()
    for step in p["etapes"]:
        if not isinstance(step, dict) or any(not texte(step.get(k)) for k in ("id", "nom", "acteur")):
            raise ProjetInvalide("Étape invalide.")
        if not step["id"] or step["id"] in ids | roles:
            raise ProjetInvalide("Identifiants des étapes invalides.")
        ids.add(step["id"])
        if any(not mesure(step.get(k)) for k in ("cycle_s", "va_s", "attente_avant_min", "stock_avant")):
            raise ProjetInvalide("Mesure invalide.")
        if approuve and (not step["nom"].strip() or (step.get("va_s") is not None and step.get("cycle_s") is not None and step["va_s"] > step["cycle_s"])):
            raise ProjetInvalide("Vérifier le nom et les temps des étapes.")
    out = p.get("sortie")
    if not isinstance(out, dict) or not all(mesure(out.get(k)) for k in ("stock", "attente_min")):
        raise ProjetInvalide("Sortie invalide.")
    if any(not texte(e.get("transfert")) or e["transfert"] not in {"Transfert", "Poussé", "Tiré", "FIFO"} for e in [*p["etapes"], out]):
        raise ProjetInvalide("Mode de transfert invalide.")
    for k in ("demande_par_jour", "minutes_disponibles_par_jour"):
        if not mesure(p.get(k)) or (approuve and p.get(k) == 0):
            raise ProjetInvalide("Paramètres de demande invalides.")
    if approuve and (not ids or not p["nom"].strip()):
        raise ProjetInvalide("Renseigner un titre et au moins une étape.")
    endpoints = ids | {k for k in roles if p[k].strip()}
    if not isinstance(p.get("flux_information"), list):
        raise ProjetInvalide("Liste des flux invalide.")
    for flow in p["flux_information"]:
        if not isinstance(flow, dict) or not all(texte(flow.get(k)) for k in ("de", "vers", "libelle")):
            raise ProjetInvalide("Flux invalide.")
        if approuve and (flow["de"] not in endpoints or flow["vers"] not in endpoints or flow["de"] == flow["vers"] or not flow["libelle"].strip()):
            raise ProjetInvalide("Vérifier les flux d’information.")
