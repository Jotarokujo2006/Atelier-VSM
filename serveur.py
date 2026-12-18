import argparse
import getpass
import hashlib
import hmac
import json
import math
import mimetypes
import os
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from contextlib import closing, contextmanager
from http import HTTPStatus
from http.cookies import SimpleCookie, CookieError
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from wsgiref.simple_server import make_server

from extraction_vsm import extract, release_gpu
from extraction_globale import GROQ_MODEL, GroqConnectionError, clean_groq_key, request_meeting, extract as extract_meeting
from extraction_structuree import extract as extract_qwen
from verification_vsm import build_review, apply_decisions
from progression import follow_audio_log
from revisions_vsm import changes, retain_edits

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("VSM_DATA", ROOT / "instance")).resolve()
ORIGIN = os.environ.get("VSM_ORIGIN", "http://127.0.0.1:8000").rstrip("/")
ROLES = {"admin", "analyste", "lecteur"}
QUALITIES = {"rapide": ("small", 1), "equilibree": ("medium", 3), "precision": ("large-v3", 5)}
FORMATS = {".wav", ".mpeg", ".mp3", ".m4a", ".ogg", ".flac", ".webm", ".aac", ".mp4"}
ASSETS = {"portail.css", "portail.js", "atelier.css", "atelier.js", "modele.js", "carte.js", "verification.js"}
UPLOAD_LIMIT = 200 * 1024 * 1024
wake = threading.Event()
GROQ_KEY = None
GROQ_OFFLINE = False
QWEN_MODEL = "qwen3:4b-instruct"


class Problem(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


@contextmanager
def database():
    with closing(sqlite3.connect(DATA / "atelier.sqlite3", timeout=15)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        with conn:
            yield conn


def initialize():
    DATA.mkdir(parents=True, exist_ok=True)
    with database() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS users(
                id INTEGER PRIMARY KEY, login TEXT UNIQUE COLLATE NOCASE,
                role TEXT NOT NULL, salt BLOB NOT NULL, digest BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions(
                token TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id), expires INTEGER);
            CREATE TABLE IF NOT EXISTS attempts(
                address TEXT PRIMARY KEY, count INTEGER NOT NULL, since INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs(
                id TEXT PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id),
                name TEXT NOT NULL, quality TEXT NOT NULL, state TEXT NOT NULL,
                created INTEGER NOT NULL, revision INTEGER NOT NULL DEFAULT 0,
                project TEXT, transcript TEXT, notes TEXT NOT NULL DEFAULT '[]', error TEXT);
        """)
        if 'verification' not in {row['name'] for row in db.execute('PRAGMA table_info(jobs)')}:
            db.execute("ALTER TABLE jobs ADD COLUMN verification TEXT NOT NULL DEFAULT '{}'")
        db.execute("CREATE TABLE IF NOT EXISTS preferences(user_id INTEGER PRIMARY KEY REFERENCES users(id), data TEXT NOT NULL)")
        db.execute("""CREATE TABLE IF NOT EXISTS corrections(
            job_id TEXT REFERENCES jobs(id) ON DELETE CASCADE, revision INTEGER, at INTEGER,
            user_id INTEGER REFERENCES users(id), changes TEXT, PRIMARY KEY(job_id,revision))""")
        for column, definition in [('title', "TEXT NOT NULL DEFAULT ''"), ('options', "TEXT NOT NULL DEFAULT '{}'")]:
            if column not in {row['name'] for row in db.execute('PRAGMA table_info(jobs)')}:
                db.execute(f'ALTER TABLE jobs ADD COLUMN {column} {definition}')
        if 'progress' not in {row['name'] for row in db.execute('PRAGMA table_info(jobs)')}:
            db.execute('ALTER TABLE jobs ADD COLUMN progress INTEGER NOT NULL DEFAULT 5')
            db.execute("UPDATE jobs SET progress=100 WHERE state IN ('brouillon','valide')")
        if 'progress_label' not in {row['name'] for row in db.execute('PRAGMA table_info(jobs)')}:
            db.execute("ALTER TABLE jobs ADD COLUMN progress_label TEXT NOT NULL DEFAULT 'En attente'")


def set_progress(job_id, percent, label):
    value = max(5, min(99, int(percent)))
    with database() as db:
        db.execute("UPDATE jobs SET progress=?,progress_label=? WHERE id=? AND state IN ('attente','transcription','extraction') AND progress<=?",
                   (value, label, job_id, value))


def preferences(user_id):
    with database() as db:
        row = db.execute('SELECT data FROM preferences WHERE user_id=?', (user_id,)).fetchone()
    defaults = {'quality': 'equilibree', 'speakers': 'auto', 'vocabulary': '', 'repair_gaps': True}
    return {**defaults, **(json.loads(row['data']) if row else {})}


def validate_preferences(data):
    if not isinstance(data, dict) or set(data) != {'quality', 'speakers', 'vocabulary', 'repair_gaps'}:
        raise Problem(400, 'Préférences invalides.')
    if not isinstance(data['quality'], str) or not isinstance(data['speakers'], str) or data['quality'] not in QUALITIES or data['speakers'] not in {'auto', '1', '2', '3', '4', '5', '6'}:
        raise Problem(400, 'Qualité ou nombre de voix invalide.')
    if not isinstance(data['vocabulary'], str) or len(data['vocabulary']) > 1000 or type(data['repair_gaps']) is not bool:
        raise Problem(400, 'Vocabulaire limité à 1 000 caractères ; option de récupération invalide.')
    return data


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600000)


def create_user(login, password, role):
    if not isinstance(login, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{2,64}", login):
        raise Problem(400, "Utiliser un identifiant de 2 à 64 lettres, chiffres, points, tirets ou underscores.")
    if not isinstance(role, str) or role not in ROLES or not isinstance(password, str) or not 12 <= len(password) <= 256:
        raise Problem(400, "Choisir un rôle valide et un mot de passe de 12 à 256 caractères.")
    salt = secrets.token_bytes(16)
    digest = hash_password(password, salt)
    try:
        with database() as db:
            db.execute("INSERT INTO users(login, role, salt, digest) VALUES (?,?,?,?)", (login, role, salt, digest))
    except sqlite3.IntegrityError:
        raise Problem(409, "Cet identifiant existe déjà.") from None


def token_hash(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def cookie_value(environ):
    jar = SimpleCookie()
    try:
        jar.load(environ.get("HTTP_COOKIE", ""))
    except CookieError:
        return ""
    return jar["atelier"].value if "atelier" in jar else ""


def session_cookie(raw, age):
    secure = "; Secure" if ORIGIN.startswith("https://") else ""
    return ("Set-Cookie", f"atelier={raw}; Path=/; HttpOnly; SameSite=Strict; Max-Age={age}{secure}")


def json_response(data, status=200, headers=()):
    return status, [("Content-Type", "application/json; charset=utf-8"), *headers], json.dumps(data, ensure_ascii=False).encode()


def file_response(path):
    return 200, [("Content-Type", (mimetypes.guess_type(path)[0] or "application/octet-stream") + "; charset=utf-8")], (ROOT / path).read_bytes()


def length(environ, limit):
    try:
        size = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        raise Problem(400, "Longueur de requête invalide.") from None
    if size <= 0 or size > limit:
        raise Problem(413, "Fichier ou requête vide ou trop volumineux.")
    return size


def body(environ):
    if environ.get("CONTENT_TYPE", "").split(";")[0] != "application/json":
        raise Problem(415, "JSON attendu.")
    try:
        data = json.loads(environ["wsgi.input"].read(length(environ, 2 * 1024 * 1024)))
    except (ValueError, UnicodeError):
        raise Problem(400, "JSON invalide.") from None
    if not isinstance(data, dict):
        raise Problem(400, "Objet JSON attendu.")
    return data


def login(environ):
    data = body(environ)
    address = environ.get("REMOTE_ADDR", "")
    now = int(time.time())
    with database() as db:
        db.execute("DELETE FROM attempts WHERE since < ?", (now - 300,))
        db.execute("INSERT INTO attempts VALUES (?,1,?) ON CONFLICT(address) DO UPDATE SET count=count+1", (address, now))
        attempts = db.execute("SELECT count FROM attempts WHERE address=?", (address,)).fetchone()[0]
        username, password = data.get("login"), data.get("password")
        user = db.execute("SELECT * FROM users WHERE login=?", (username,)).fetchone() if isinstance(username, str) else None
    if attempts > 15:
        raise Problem(429, "Trop de tentatives. Réessayer dans cinq minutes.")
    if not isinstance(password, str) or len(password) > 256:
        raise Problem(401, "Identifiant ou mot de passe incorrect.")
    digest = hash_password(password, user["salt"] if user else bytes(16))
    if not user or not hmac.compare_digest(digest, user["digest"]):
        raise Problem(401, "Identifiant ou mot de passe incorrect.")
    token = secrets.token_urlsafe(32)
    with database() as db:
        db.execute("DELETE FROM attempts WHERE address=?", (address,))
        db.execute("DELETE FROM sessions WHERE expires<=? OR token=?", (now, token_hash(cookie_value(environ))))
        db.execute("INSERT INTO sessions VALUES (?,?,?)", (token_hash(token), user["id"], now + 43200))
    return json_response({"login": user["login"], "role": user["role"]}, headers=[session_cookie(token, 43200)])


def can_edit(user, job):
    return user["role"] == "admin" or (user["role"] == "analyste" and job["owner"] == user["id"])


def change_password(environ, user, session):
    data = body(environ)
    current, password = data.get("current"), data.get("password")
    if not isinstance(password, str) or not 12 <= len(password) <= 256:
        raise Problem(400, "Choisir un mot de passe de 12 à 256 caractères.")
    if not isinstance(current, str) or len(current) > 256:
        raise Problem(400, "Mot de passe actuel incorrect.")
    with database() as db:
        credentials = db.execute("SELECT salt,digest FROM users WHERE id=?", (user["id"],)).fetchone()
    digest = hash_password(current, credentials["salt"])
    if not hmac.compare_digest(digest, credentials["digest"]):
        raise Problem(400, "Mot de passe actuel incorrect.")
    salt = secrets.token_bytes(16)
    new_digest = hash_password(password, salt)
    with database() as db:
        changed = db.execute("UPDATE users SET salt=?,digest=? WHERE id=? AND digest=?",
                             (salt, new_digest, user["id"], digest)).rowcount
        if not changed:
            raise Problem(409, "Le mot de passe a déjà changé. Réessayer.")
        db.execute("DELETE FROM sessions WHERE user_id=? AND token<>?", (user["id"], session))
    return json_response({})


def visible_job(user, job_id):
    with database() as db:
        row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not row or (not can_edit(user, row) and row["state"] != "valide"):
        raise Problem(404, "Projet introuvable.")
    return row


def upload(environ, user):
    if user["role"] == "lecteur":
        raise Problem(403, "Un compte analyste est nécessaire.")
    params = parse_qs(environ.get("QUERY_STRING", ""))
    name = params.get("name", [""])[0].replace("\\", "/").rsplit("/", 1)[-1]
    quality = params.get("quality", [""])[0]
    options = preferences(user['id'])
    if not quality:
        quality = options['quality']
    speakers = params.get('speakers', [options['speakers']])[0]
    options = validate_preferences({**options, 'speakers': speakers, 'quality': quality})
    engine = params.get("engine", [""])[0]
    if engine not in ("", "groq", "qwen"):
        raise Problem(400, "Modèle d'extraction inconnu.")
    if (not engine and GROQ_KEY) or (engine == "groq" and not GROQ_KEY):
        raise Problem(409, "Le moteur d'analyse a changé. Actualiser la page avant l'envoi.")
    if engine:
        options["engine"] = engine
    if params.get('allow_guesses', ['0'])[0] == '1':
        options['allow_guesses'] = True
    title = params.get('title', [''])[0].strip()
    if len(title) > 160:
        raise Problem(400, 'Le nom du projet est limité à 160 caractères.')
    ext = Path(name).suffix.lower()
    if ext not in FORMATS or len(name) > 240 or quality not in QUALITIES:
        raise Problem(400, "Choisir un fichier audio compatible et une qualité.")
    remaining = length(environ, UPLOAD_LIMIT)
    job_id = uuid.uuid4().hex
    folder = DATA / job_id
    folder.mkdir()
    try:
        with (folder / ("source" + ext)).open("xb") as stream:
            while remaining:
                block = environ["wsgi.input"].read(min(remaining, 1024 * 1024))
                if not block:
                    raise Problem(400, "Envoi interrompu.")
                stream.write(block)
                remaining -= len(block)
        with database() as db:
            db.execute("INSERT INTO jobs(id,owner,name,quality,state,created,title,options) VALUES (?,?,?,?,?,?,?,?)",
                       (job_id, user["id"], name, quality, "attente", int(time.time()), title, json.dumps(options)))
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    wake.set()
    return json_response({"id": job_id}, 201)


def transcribe(job, source, work):
    release_gpu()
    model, beam = QUALITIES[job["quality"]]
    executable = os.environ.get("VSM_AUDIO_PYTHON", sys.executable)
    command = [executable, str(ROOT / "audio/transcribe.py"), str(source),
               "--model", model, "--beam-size", str(beam), "--output-dir", str(work),
               "--cache-dir", str(DATA / "audio-cache"), "--whisper-device", os.environ.get("VSM_WHISPER_DEVICE", "auto"),
               "--diarization-device", os.environ.get("VSM_DIARIZATION_DEVICE", "auto")]
    options = json.loads(job['options']) if 'options' in job.keys() else {}
    if job["quality"] == "precision":
        command.append("--no-vad")
    if options.get('speakers', 'auto') != 'auto':
        command.extend(['--num-speakers', options['speakers']])
    if options.get('vocabulary'):
        command.extend(['--initial-prompt', options['vocabulary']])
    if options.get('repair_gaps') is False:
        command.append('--no-repair-gaps')
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    for key in ("GROQ_API_KEY", "VSM_API_KEY"):
        env.pop(key, None)
    stop = threading.Event()
    monitor = None
    if 'id' in job.keys():
        monitor = threading.Thread(target=follow_audio_log, args=(work / 'traitement.log', stop,
            lambda value, label: set_progress(job['id'], value, label)), daemon=True)
        monitor.start()
    try:
        with (work / "traitement.log").open("wb") as log:
            run = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, env=env, timeout=6 * 3600)
    finally:
        stop.set()
        if monitor:
            monitor.join(timeout=2)
    if run.returncode:
        with (work / "traitement.log").open("rb") as log:
            log.seek(max(0, log.seek(0, os.SEEK_END) - 8192))
            detail = log.read().decode("utf-8", "replace").lower()
        if "no module named" in detail:
            raise RuntimeError("Dépendances audio manquantes. Installer audio/requirements.txt dans l’environnement du transcripteur.")
        if "401" in detail or "403" in detail or "gated" in detail:
            raise RuntimeError("Accès au modèle refusé. Vérifier HF_TOKEN et accepter les conditions du modèle Pyannote.")
        if "out of memory" in detail:
            raise RuntimeError("Mémoire insuffisante. Créer un traitement avec une qualité plus légère.")
        raise RuntimeError("Transcription impossible. Vérifier le fichier, les dépendances audio, l’accès aux modèles et HF_TOKEN.")
    return json.loads((work / (source.stem + ".json")).read_text(encoding="utf-8"))


def recent_corrections(job_id):
    with database() as db:
        rows = db.execute("SELECT revision, at, changes FROM corrections WHERE job_id=? ORDER BY revision DESC LIMIT 10",
                          (job_id,)).fetchall()
    return [dict(revision=r["revision"], at=r["at"], changes=json.loads(r["changes"])) for r in rows]


def corrected_copy(job, data):
    if job["state"] not in ("valide","brouillon") or not job["project"] or data.get("revision") != job["revision"]:
        raise Problem(409,"La version a changé. Recharger la carte.")
    folder = DATA / job["id"]
    original = folder / "transcript.json"
    if not original.exists():
        raise Problem(404,"Transcription originale indisponible.")
    transcript = json.loads(original.read_text(encoding="utf-8"))
    rows = transcript.get("speaker_segments") or transcript.get("segments") or []
    texts = data.get("texts")
    if (not rows or not isinstance(texts,list) or len(texts)!=len(rows)
            or any(not isinstance(s,str) or len(s)>16000 for s in texts) or not any(s.strip() for s in texts)):
        raise Problem(400,"Transcription vide ou segments invalides.")
    edits = [dict(r,text=s.strip(),words=[]) for r,s in zip(rows,texts) if s.strip()]
    # Never let the original ASR stream take precedence over user edits.
    transcript = {"segments":edits,"speaker_segments":edits,"source_file":job["name"]}
    new_id = uuid.uuid4().hex
    dest = DATA / new_id
    dest.mkdir()
    try:
        audio = folder / ("source"+Path(job["name"]).suffix.lower())
        if audio.exists():
            shutil.copyfile(audio,dest/audio.name)
        diagnostic = folder/"extraction.json"
        initial = json.loads(diagnostic.read_text(encoding="utf8")).get("project") if diagnostic.exists() else {}
        previous = dict(project=json.loads(job["project"]),initial=initial,verification=json.loads(job["verification"]),
                        approved=job["state"]=="valide",source=job["id"])
        for name, value in [("transcript",transcript),("previous",previous)]:
            (dest/(name+".json")).write_text(json.dumps(value,ensure_ascii=False),encoding="utf8")
        options = json.loads(job["options"])
        options.pop("model_used", None)
        options["vocabulary"] = preferences(job["owner"]).get("vocabulary","")
        title = (job["title"] or Path(job["name"]).stem)[:140]+" · révision"
        with database() as db:
            db.execute("INSERT INTO jobs(id,owner,name,quality,state,created,title,options) VALUES (?,?,?,?,?,?,?,?)",
                       (new_id,job["owner"],job["name"],job["quality"],"attente",int(time.time()),title,json.dumps(options)))
    except Exception:
        shutil.rmtree(dest,ignore_errors=True)
        raise
    wake.set()
    return json_response({"id":new_id},201)


def extract_job(transcript, options, folder, job_id):
    global GROQ_OFFLINE
    requested = options.get("engine")
    diagnostic = folder / "extraction.json"
    fallback = ""
    label = ""

    def progress(fraction, message):
        prefix = f"{label} · " if label else ""
        set_progress(job_id, 45 + int(50 * fraction), prefix + message)

    settings = dict(allow_guesses=options.get("allow_guesses") is True, diagnostics=diagnostic, progress=progress)
    if requested == "groq":
        label = "Groq"
        if GROQ_KEY:
            try:
                result = extract_meeting(transcript, GROQ_MODEL, "api", groq_key=GROQ_KEY, **settings)
            except GroqConnectionError:
                GROQ_OFFLINE = True
                fallback = "Connexion à Groq interrompue. Analyse reprise avec Qwen en local."
            else:
                GROQ_OFFLINE = False
                options["model_used"] = "Groq"
                return result
        else:
            fallback = "Clé Groq indisponible. Analyse reprise avec Qwen en local."
    local = requested in ("groq", "qwen")
    if local:
        label = "Qwen (relais local)" if fallback else "Qwen"
        progress(0, fallback or "Extraction locale")
    try:
        if local:
            project, notes = extract_qwen(transcript, QWEN_MODEL, **settings)
        else:
            project, notes = extract(transcript, **settings)
    except RuntimeError:
        if not diagnostic.exists():
            raise
        partial = json.loads(diagnostic.read_text(encoding="utf-8"))
        if local and partial.get("mode") == "llm_error":
            raise RuntimeError(f"{fallback} Qwen indisponible. Vérifier Ollama et le modèle {QWEN_MODEL}, puis relancer.".strip()) from None
        if "project" not in partial:
            raise
        project, notes = partial["project"], partial.get("notes", [])
        notes.append("Analyse partielle : vérifier le brouillon et compléter les données manquantes.")
    if local:
        options["model_used"] = label
    if fallback:
        notes.insert(0, fallback)
    return project, notes


def process_one(engine=transcribe):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        job = db.execute("SELECT * FROM jobs WHERE state='attente' ORDER BY created,rowid LIMIT 1").fetchone()
        if not job:
            return False
        db.execute("UPDATE jobs SET state='transcription',progress=6,progress_label='Préparation audio' WHERE id=?", (job["id"],))
    folder = DATA / job["id"]
    started = time.perf_counter()
    try:
        options = json.loads(job["options"] or "{}")
        source = folder / ("source" + Path(job["name"]).suffix.lower())
        work = folder / "processing"
        work.mkdir(exist_ok=True)
        saved = folder / "transcript.json"
        transcript = json.loads(saved.read_text(encoding="utf-8")) if saved.exists() else engine(job, source, work)
        (folder / "transcript.json").write_text(json.dumps(transcript, ensure_ascii=False, indent=2), encoding="utf-8")
        transcript["source_file"] = job["name"]
        transcript["vocabulary"] = options.get("vocabulary", "")
        audio_seconds = time.perf_counter() - started
        with database() as db:
            db.execute("UPDATE jobs SET state='extraction',progress=45,progress_label='Extraction des données' WHERE id=?", (job["id"],))
        try:
            project, notes = extract_job(transcript, options, folder, job["id"])
        except ValueError as exc:
            project = {"version": 1, "nom": Path(job["name"]).stem, "etapes": []}
            notes = [str(exc), "Compléter les étapes à partir de la transcription."]
        notes.extend(transcript.get("quality_warnings") or [])
        set_progress(job['id'], 97, 'Vérification des données et des sources')
        if job['title']:
            project['nom'] = job['title']
        diagnostic = folder / 'extraction.json'
        report = json.loads(diagnostic.read_text(encoding='utf-8')) if diagnostic.exists() else {}
        review = report.get('verification') or build_review(project, report.get('grounded', []), report.get('source_segments', transcript.get('segments', [])), notes)
        previous = folder/"previous.json"
        if previous.exists() and project.get("sortie"):
            retain_edits(json.loads(previous.read_text(encoding="utf8")),project,review,notes)
        if report.get('mode') in {'llm_partial', 'llm_error'}:
            review['issues'].append({'id': 'analyse-partielle', 'target': {'scope': 'structure'},
                'label': 'Analyse partielle : vérifier la couverture de la réunion', 'kind': 'structure', 'sources': [], 'status': 'pending'})
        duration = time.perf_counter() - started
        (folder / "timings.json").write_text(json.dumps({"audio_seconds": round(audio_seconds, 3),
            "extraction_seconds": round(duration - audio_seconds, 3), "total_seconds": round(duration, 3),
            "audio_stages": transcript.get("timings_seconds", {})}, indent=2), encoding="utf-8")
        notes.append(f"Durées : audio {audio_seconds:.0f} s ; extraction {duration - audio_seconds:.0f} s ; total {duration:.0f} s.")
        lines = []
        for segment in transcript.get("speaker_segments") or transcript.get("segments", []):
            speaker = segment.get("speaker") or "Intervenant"
            flag = " [incertain]" if segment.get("overlap") or segment.get("uncertain") else ""
            lines.append(f"[{segment['start']:.1f} s] {speaker}{flag} · {segment['text']}")
        with database() as db:
            db.execute("UPDATE jobs SET state='brouillon',progress=100,progress_label='Brouillon disponible',project=?,notes=?,transcript=?,verification=?,options=? WHERE id=?",
                       (json.dumps(project), json.dumps(notes), "\n".join(lines), json.dumps(review), json.dumps(options), job["id"]))
    except Exception as exc:
        message = str(exc) if isinstance(exc, RuntimeError) else "Traitement interrompu. Vérifier l’installation audio et réessayer."
        with database() as db:
            db.execute("UPDATE jobs SET state='erreur',progress_label='Traitement interrompu',error=? WHERE id=?", (message, job["id"]))
    return True


def worker():
    while True:
        if not process_one():
            wake.wait(3)
            wake.clear()


def check_project(p, approved):
    if not isinstance(p, dict) or p.get("version") != 1 or not isinstance(p.get("etapes"), list):
        raise Problem(400, "Format du projet invalide.")

    def string(value):
        return isinstance(value, str)

    def measure(value):
        return value is None or (type(value) in (int, float) and math.isfinite(value) and value >= 0)

    for key in ("nom", "fournisseur", "client", "pilotage"):
        if not string(p.get(key)):
            raise Problem(400, "Champ texte invalide.")
    roles = {"fournisseur", "pilotage", "client"}
    if "relais" in p:
        if not string(p["relais"]):
            raise Problem(400, "Service intermédiaire invalide.")
        roles.add("relais")
    ids = set()
    if not measure(p.get("takt_declare_s")):
        raise Problem(400,"Takt annoncé invalide.")
    for step in p["etapes"]:
        if not isinstance(step, dict) or any(not string(step.get(k)) for k in ("id","nom","acteur")):
            raise Problem(400, "Étape invalide.")
        if not step["id"] or step["id"] in ids | roles:
            raise Problem(400, "Identifiants des étapes invalides.")
        ids.add(step["id"])
        if not measure(step.get("capacite")) or step.get("type","") not in ("","operation","stockage"):
            raise Problem(400,"Nature ou capacité invalide.")
        if approved and step.get("capacite") is not None and measure(step.get("stock_avant")) and (step.get("stock_avant") or 0)>step["capacite"]:
            raise Problem(400,"Le stock dépasse la capacité.")
        if any(not measure(step.get(k)) for k in ("cycle_s","va_s","attente_avant_min","stock_avant")):
            raise Problem(400, "Mesure invalide.")
        if approved and (not step["nom"].strip() or (step.get("va_s") is not None and step.get("cycle_s") is not None and step["va_s"] > step["cycle_s"])):
            raise Problem(400, "Vérifier le nom et les temps des étapes.")
    if "liaisons" in p:
        edges = p["liaisons"]
        if not isinstance(edges,list) or (approved and len(ids)>1 and not edges):
            raise Problem(400,"Parcours physique invalide.")
        pairs=set()
        for edge in edges:
            if not isinstance(edge,dict) or not all(string(edge.get(k)) for k in ("de","vers","libelle")):
                raise Problem(400,"Format de liaison invalide.")
            a,b=edge["de"],edge["vers"]
            if approved and (a==b or a not in ids or b not in ids or (a,b) in pairs):
                raise Problem(400,"Liaison physique en double ou invalide.")
            pairs.add((a,b))
    modes = {"Transfert","Poussé","Tiré","FIFO"}
    out = p.get("sortie")
    if not isinstance(out, dict) or not all(measure(out.get(k)) for k in ("stock", "attente_min")):
        raise Problem(400, "Sortie invalide.")
    if any(not string(e.get("transfert")) or e["transfert"] not in modes for e in [*p["etapes"], out]):
        raise Problem(400, "Mode de transfert invalide.")
    for k in ("demande_par_jour", "minutes_disponibles_par_jour"):
        if not measure(p.get(k)) or (approved and p.get(k) == 0):
            raise Problem(400, "Paramètres de demande invalides.")
    if approved and (not ids or not p["nom"].strip()):
        raise Problem(400, "Renseigner un titre et au moins une étape.")
    endpoints = ids | {k for k in roles if p[k].strip()}
    if not isinstance(p.get("flux_information"), list):
        raise Problem(400, "Liste des flux invalide.")
    for flow in p["flux_information"]:
        if not isinstance(flow, dict) or not all(string(flow.get(k)) for k in ("de","vers","libelle")):
            raise Problem(400, "Flux invalide.")
        if approved and (flow["de"] not in endpoints or flow["vers"] not in endpoints or flow["de"] == flow["vers"] or not flow["libelle"].strip()):
            raise Problem(400, "Vérifier les flux d’information.")


def route(e):
    path, method = e["PATH_INFO"], e["REQUEST_METHOD"]
    if e.get("HTTP_HOST", "").lower() != urlsplit(ORIGIN).netloc.lower():
        raise Problem(400, "Adresse du serveur incorrecte.")
    if method not in ("GET","POST"):
        raise Problem(405, "Méthode non autorisée.")
    if method == "POST" and (e.get("HTTP_X_ATELIER_REQUEST") != "1" or e.get("HTTP_ORIGIN", ORIGIN) != ORIGIN):
        raise Problem(403, "Origine de requête non autorisée.")
    if path == "/" and method == "GET":
        return file_response("index.html")
    if path.rsplit("/", 1)[0] in ("/assets", "/carte") and path.rsplit("/", 1)[-1] in ASSETS and method == "GET":
        return file_response(path.rsplit("/", 1)[-1])
    if path == "/api/login" and method == "POST":
        return login(e)
    if path == "/api/register" and method == "POST":
        data = body(e)
        create_user(data.get("login"), data.get("password"), "lecteur")
        return json_response({}, 201)
    digest = token_hash(cookie_value(e))
    with database() as db:
        user = db.execute("SELECT u.id,u.login,u.role FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token=? AND s.expires>?",
                          (digest, int(time.time()))).fetchone()
    if not user:
        if path.startswith("/carte/") and method == "GET":
            return 303, [("Location","/")], b""
        raise Problem(401, "Veuillez vous connecter.")
    if path == "/api/me" and method == "GET":
        return json_response({**dict(user), 'demo': os.environ.get('VSM_DEMO') == '1', 'groq': bool(GROQ_KEY),
                              'groq_offline': GROQ_OFFLINE})
    if path == '/api/preferences':
        if method == 'GET':
            return json_response(preferences(user['id']))
        data = validate_preferences(body(e))
        with database() as db:
            db.execute('INSERT INTO preferences(user_id,data) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET data=excluded.data', (user['id'], json.dumps(data)))
        return json_response(data)
    if path == "/api/password" and method == "POST":
        return change_password(e, user, digest)
    if path == "/api/logout" and method == "POST":
        with database() as db:
            db.execute("DELETE FROM sessions WHERE token=?", (digest,))
        return json_response({}, headers=[session_cookie("", 0)])
    if path == "/api/users" and method == "POST" and user["role"] == "admin":
        data = body(e)
        create_user(data.get("login"), data.get("password"), data.get("role"))
        return json_response({}, 201)
    if path == '/api/users' and method == 'GET' and user['role'] == 'admin':
        with database() as db:
            users = db.execute('SELECT login,role FROM users ORDER BY login').fetchall()
        return json_response([dict(u) for u in users])
    if path == "/api/users":
        raise Problem(403, "Compte administrateur requis.")
    if path == "/api/jobs":
        if method == "POST":
            return upload(e, user)
        with database() as db:
            rows = db.execute("""SELECT id,name,title,quality,state,error,created,progress,progress_label,
                json_extract(options,'$.model_used') AS model_used FROM jobs
                WHERE ?='admin' OR (owner=? AND ?='analyste') OR state='valide' ORDER BY created DESC,rowid DESC""",
                (user["role"], user["id"], user["role"])).fetchall()
        return json_response([dict(row) for row in rows])
    match = re.fullmatch(r"/(carte|api/jobs)/([a-f0-9]{32})(/retry|/audio|/transcript)?", path)
    if not match:
        raise Problem(404, "Page introuvable.")
    job = visible_job(user, match[2])
    editable = can_edit(user, job)
    if editable and job['project'] and not json.loads(job['verification']).get('version'):
        job = dict(job)
        diagnostic = DATA / job['id'] / 'extraction.json'
        report = json.loads(diagnostic.read_text(encoding='utf-8')) if diagnostic.exists() else {}
        review = build_review(json.loads(job['project']), report.get('grounded', []), report.get('source_segments', []), json.loads(job['notes']))
        job['verification'] = json.dumps(review)
        with database() as db:
            db.execute("UPDATE jobs SET verification=? WHERE id=? AND verification='{}'", (job['verification'], job['id']))
    if match[1] == "carte" and not match[3] and method == "GET" and job["project"]:
        return file_response("carte.html")
    if match[1] != "api/jobs":
        raise Problem(404, "Carte indisponible.")
    if match[3] == "/transcript":
        if not editable:
            raise Problem(403,"Accès réservé à la révision.")
        if method=="POST":
            return corrected_copy(job,body(e))
        original=DATA/job["id"]/"transcript.json"
        if method!="GET" or not original.exists():
            raise Problem(404,"Transcription indisponible.")
        source=json.loads(original.read_text(encoding="utf8"))
        rows=source.get("speaker_segments") or source.get("segments",[])
        return json_response([{k:r.get(k) for k in ("start","speaker","text")} for r in rows])
    if match[3] == '/audio':
        if method != 'GET' or not editable:
            raise Problem(403, 'Écoute réservée aux personnes qui vérifient le brouillon.')
        source = DATA / job['id'] / ('source' + Path(job['name']).suffix.lower())
        if not source.exists():
            raise Problem(404, 'Enregistrement indisponible pour cet ancien traitement.')
        content = source.read_bytes()
        size = len(content)
        headers = [('Content-Type', mimetypes.guess_type(str(source))[0] or 'application/octet-stream'), ('Accept-Ranges', 'bytes')]
        requested = e.get('HTTP_RANGE')
        if requested:
            interval = re.fullmatch(r'bytes=(\d*)-(\d*)', requested)
            if not interval or not any(interval.groups()):
                raise Problem(416, 'Plage audio invalide.')
            start = int(interval[1]) if interval[1] else max(0, size - int(interval[2]))
            end = min(size - 1, int(interval[2])) if interval[1] and interval[2] else size - 1
            if start > end or start >= size:
                raise Problem(416, 'Plage audio invalide.')
            headers.append(('Content-Range', f'bytes {start}-{end}/{size}'))
            return 206, headers, content[start:end+1]
        return 200, headers, content
    if method == "GET" and not match[3]:
        return json_response({"state":job["state"], "editable":editable, "revision":job["revision"],
            "corrections": recent_corrections(job["id"]) if editable and job["revision"] else [],
            'progress': job['progress'], 'progress_label': job['progress_label'],
            "project":json.loads(job["project"]) if job["project"] else None,
            "transcript":job["transcript"] if editable else "", "notes":json.loads(job["notes"]) if editable else [],
            "verification": json.loads(job['verification']) if editable else {},
            "audio_url": '/api/jobs/' + job['id'] + '/audio' if editable and (DATA / job['id'] / ('source' + Path(job['name']).suffix.lower())).exists() else None})
    if not editable or method != "POST":
        raise Problem(403, "Modification non autorisée.")
    if match[3]:
        with database() as db:
            count = db.execute("UPDATE jobs SET state='attente',progress=5,progress_label='En attente',error=NULL WHERE id=? AND state='erreur'", (job["id"],)).rowcount
        if not count:
            raise Problem(409, "Ce traitement ne peut pas être relancé.")
        wake.set()
        return json_response({})
    data = body(e)
    approved = data.get("approved")
    if type(approved) is not bool or type(data.get("revision")) is not int:
        raise Problem(400, "Version ou statut invalide.")
    check_project(data.get("project"), approved)
    try:
        review = apply_decisions(json.loads(job['verification']), data.get('decisions', []), data['project'], user['id'], approved)
    except ValueError as exc:
        raise Problem(400, str(exc)) from exc
    with database() as db:
        result = db.execute("""UPDATE jobs SET project=?, revision=revision+1, state=?, verification=?, title=?
            WHERE id=? AND revision=? AND state IN ('brouillon','valide')""",
            (json.dumps(data["project"]), "valide" if approved else "brouillon", json.dumps(review), data['project']['nom'][:160], job["id"], data["revision"]))
        if result.rowcount != 1:
            raise Problem(409, "Une autre version a été enregistrée. Exporte ton JSON puis recharge la page.")
        delta=changes(json.loads(job["project"]),data["project"])
        if delta:
            db.execute("INSERT INTO corrections VALUES(?,?,?,?,?)",
                       (job["id"],data["revision"]+1,int(time.time()),user["id"],json.dumps(delta)))
    return json_response({"revision":data["revision"]+1, 'verification': review,
                          "corrections":recent_corrections(job["id"])})


def application(environ, start):
    try:
        status, headers, content = route(environ)
    except Problem as exc:
        status, headers, content = json_response({"error":str(exc)}, exc.status)
    except Exception:
        import traceback
        traceback.print_exc()
        status, headers, content = json_response({"error":"Erreur interne du serveur."}, 500)
    headers.extend([("Content-Length",str(len(content))), ("Cache-Control","no-store"),
                    ("X-Content-Type-Options","nosniff"), ("Referrer-Policy","same-origin"),
                    ("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")])
    start(f"{status} {HTTPStatus(status).phrase}", headers)
    return [content]


def connect_groq():
    global GROQ_OFFLINE
    GROQ_OFFLINE = False
    key = os.environ.get("GROQ_API_KEY", "").strip()
    if not key:
        try:
            with socket.create_connection(("api.groq.com", 443), timeout=4):
                pass
        except OSError:
            GROQ_OFFLINE = True
            print("Groq hors ligne. Qwen sélectionné par défaut.", flush=True)
            return None
        if not sys.stdin.isatty():
            return None
        key = getpass.getpass("Clé Groq (saisie masquée, Entrée sans clé pour Qwen) : ").strip()
        if not key:
            return None
    key = clean_groq_key(key)
    print("Vérification de Groq avec une phrase fictive…", flush=True)
    try:
        request_meeting([{"text": "Au montage, le temps de cycle est de 30 secondes."}],
                        GROQ_MODEL, "api", groq_key=key)
    except GroqConnectionError:
        GROQ_OFFLINE = True
        print("Groq hors ligne. Qwen sélectionné par défaut.", flush=True)
    else:
        print("Groq connecté. Choisir Groq ou Qwen dans Nouvelle analyse.", flush=True)
    return key


def create_demo(login):
    project = json.loads(Path(__file__).with_name("exemple-pompes.json").read_text(encoding="utf-8"))
    project["nom"] = "Démonstration — Assemblage de pompes"
    check_project(project, approved=True)
    with database() as db:
        owner = db.execute("SELECT id, role FROM users WHERE login=?", (login,)).fetchone()
        if owner is None or owner["role"] not in ("admin", "analyste"):
            raise Problem(400, "Choisir un compte administrateur ou analyste existant.")
        job_id = uuid.uuid5(uuid.NAMESPACE_URL, f"atelier-vsm/demo/pompes/{owner['id']}").hex
        db.execute(
            """INSERT INTO jobs (id, owner, name, quality, state, created, project, notes,
                                 title, progress, progress_label)
               VALUES (?, ?, 'exemple-pompes.json', 'rapide', 'brouillon', ?, ?, ?, ?, 100, 'À vérifier')
               ON CONFLICT(id) DO NOTHING""",
            (job_id, owner["id"], int(time.time()), json.dumps(project),
             json.dumps(["Cas fictif fourni avec le projet. Aucune transcription associée."]),
             project["nom"]),
        )
    return job_id


def initialize_default_admin():
    with database() as db:
        if db.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None:
            return
    if not sys.stdin.isatty():
        raise RuntimeError("Créer le premier compte avec serveur.py init-admin.")
    password = getpass.getpass("Mot de passe administrateur (12 caractères minimum) : ")
    if password != getpass.getpass("Confirmer : "):
        raise RuntimeError("Les mots de passe diffèrent.")
    create_user("admin", password, "admin")


def main():
    global GROQ_KEY
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["init-admin", "demo", "run"])
    parser.add_argument("--login", default="admin")
    parser.add_argument("--groq", action="store_true", help="Analyser les nouvelles transcriptions avec Groq")
    args = parser.parse_args()
    initialize()
    if args.command == "init-admin":
        password = getpass.getpass("Mot de passe administrateur (12 caractères minimum) : ")
        if password != getpass.getpass("Confirmer : "):
            parser.exit(1, "Les mots de passe diffèrent.\n")
        try:
            create_user(args.login, password, "admin")
        except Problem as exc:
            parser.exit(1, str(exc) + "\n")
        print("Compte administrateur créé.")
        return
    if args.command == "demo":
        try:
            job_id = create_demo(args.login)
        except Problem as exc:
            parser.exit(1, str(exc) + "\n")
        print(f"Carte de démonstration : {ORIGIN}/carte/{job_id}")
        return
    address = urlsplit(ORIGIN)
    with make_server("127.0.0.1", address.port or 8000, application) as server:
        try:
            initialize_default_admin()
        except (Problem, RuntimeError, EOFError, KeyboardInterrupt) as exc:
            parser.exit(1, f"Initialisation annulée. {exc}\n")
        if args.groq or os.environ.get("GROQ_API_KEY", "").strip():
            try:
                GROQ_KEY = connect_groq()
            except (EOFError, KeyboardInterrupt):
                parser.exit(1, "Démarrage annulé.\n")
            except RuntimeError as exc:
                print(f"{exc}\nDémarrage avec Qwen uniquement.", flush=True)
        with database() as db:
            db.execute("UPDATE jobs SET state='attente',progress=5,progress_label='Reprise en attente' WHERE state IN ('transcription','extraction')")
        threading.Thread(target=worker, daemon=True).start()
        print(f"Atelier VSM · {ORIGIN}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
