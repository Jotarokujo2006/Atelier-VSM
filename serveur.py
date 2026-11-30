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

from convertir_transcription import convert

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("VSM_DATA", ROOT / "instance")).resolve()
ORIGIN = os.environ.get("VSM_ORIGIN", "http://127.0.0.1:8000").rstrip("/")
ROLES = {"admin", "analyste", "lecteur"}
QUALITIES = {"rapide": ("small", 1), "equilibree": ("medium", 3), "precision": ("large-v3", 5)}
FORMATS = {".wav", ".mp3", ".m4a", ".ogg", ".flac", ".webm", ".aac", ".mp4"}
ASSETS = {"portail.css", "portail.js", "atelier.css", "atelier.js", "modele.js", "carte.js"}
UPLOAD_LIMIT = 200 * 1024 * 1024
wake = threading.Event()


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
            db.execute("INSERT INTO jobs(id,owner,name,quality,state,created) VALUES (?,?,?,?,?,?)",
                       (job_id, user["id"], name, quality, "attente", int(time.time())))
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    wake.set()
    return json_response({"id": job_id}, 201)


def transcribe(job, source, work):
    model, beam = QUALITIES[job["quality"]]
    executable = os.environ.get("VSM_AUDIO_PYTHON", sys.executable)
    command = [executable, str(ROOT / "audio/transcribe.py"), str(source),
               "--model", model, "--beam-size", str(beam), "--output-dir", str(work),
               "--cache-dir", str(work / "cache"), "--whisper-device", os.environ.get("VSM_WHISPER_DEVICE", "cpu"),
               "--diarization-device", os.environ.get("VSM_DIARIZATION_DEVICE", "auto")]
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    with (work / "traitement.log").open("wb") as log:
        run = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, env=env, timeout=6 * 3600)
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
    return json.loads((work / "source.json").read_text(encoding="utf-8"))


def process_one(engine=transcribe):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        job = db.execute("SELECT * FROM jobs WHERE state='attente' ORDER BY created,rowid LIMIT 1").fetchone()
        if not job:
            return False
        db.execute("UPDATE jobs SET state='transcription' WHERE id=?", (job["id"],))
    folder = DATA / job["id"]
    try:
        source = folder / ("source" + Path(job["name"]).suffix.lower())
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            transcript = engine(job, source, Path(temp))
        transcript["source_file"] = job["name"]
        try:
            project, notes = convert(transcript)
        except ValueError as exc:
            project = {"version": 1, "nom": Path(job["name"]).stem, "etapes": []}
            notes = [str(exc), "Compléter les étapes à partir de la transcription."]
        notes.extend(transcript.get("quality_warnings") or [])
        lines = []
        for segment in transcript.get("speaker_segments") or transcript.get("segments", []):
            speaker = segment.get("speaker") or "Intervenant"
            flag = " [incertain]" if segment.get("overlap") or segment.get("uncertain") else ""
            lines.append(f"[{segment['start']:.1f} s] {speaker}{flag} · {segment['text']}")
        with database() as db:
            db.execute("UPDATE jobs SET state='brouillon',project=?,notes=?,transcript=? WHERE id=?",
                       (json.dumps(project), json.dumps(notes), "\n".join(lines), job["id"]))
        shutil.rmtree(folder, ignore_errors=True)
    except Exception as exc:
        message = str(exc) if isinstance(exc, RuntimeError) else "Traitement interrompu. Vérifier l’installation audio et réessayer."
        with database() as db:
            db.execute("UPDATE jobs SET state='erreur',error=? WHERE id=?", (message, job["id"]))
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
    ids = set()
    for step in p["etapes"]:
        if not isinstance(step, dict) or any(not string(step.get(k)) for k in ("id","nom","acteur")):
            raise Problem(400, "Étape invalide.")
        if not step["id"] or step["id"] in ids | roles:
            raise Problem(400, "Identifiants des étapes invalides.")
        ids.add(step["id"])
        if any(not measure(step.get(k)) for k in ("cycle_s","va_s","attente_avant_min","stock_avant")):
            raise Problem(400, "Mesure invalide.")
        if approved and (not step["nom"].strip() or (step.get("va_s") is not None and step.get("cycle_s") is not None and step["va_s"] > step["cycle_s"])):
            raise Problem(400, "Vérifier le nom et les temps des étapes.")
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
        return json_response(dict(user))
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
    if path == "/api/users":
        raise Problem(403, "Compte administrateur requis.")
    if path == "/api/jobs":
        if method == "POST":
            return upload(e, user)
        with database() as db:
            rows = db.execute("""SELECT id,name,quality,state,error,created FROM jobs
                WHERE ?='admin' OR (owner=? AND ?='analyste') OR state='valide' ORDER BY created DESC,rowid DESC""",
                (user["role"], user["id"], user["role"])).fetchall()
        return json_response([dict(row) for row in rows])
    match = re.fullmatch(r"/(carte|api/jobs)/([a-f0-9]{32})(/retry)?", path)
    if not match:
        raise Problem(404, "Page introuvable.")
    job = visible_job(user, match[2])
    editable = can_edit(user, job)
    if match[1] == "carte" and not match[3] and method == "GET" and job["project"]:
        return file_response("carte.html")
    if match[1] != "api/jobs":
        raise Problem(404, "Carte indisponible.")
    if method == "GET" and not match[3]:
        return json_response({"state":job["state"], "editable":editable, "revision":job["revision"],
            "project":json.loads(job["project"]) if job["project"] else None,
            "transcript":job["transcript"] if editable else "", "notes":json.loads(job["notes"]) if editable else []})
    if not editable or method != "POST":
        raise Problem(403, "Modification non autorisée.")
    if match[3]:
        with database() as db:
            count = db.execute("UPDATE jobs SET state='attente', error=NULL WHERE id=? AND state='erreur'", (job["id"],)).rowcount
        if not count:
            raise Problem(409, "Ce traitement ne peut pas être relancé.")
        wake.set()
        return json_response({})
    data = body(e)
    approved = data.get("approved")
    if type(approved) is not bool or type(data.get("revision")) is not int:
        raise Problem(400, "Version ou statut invalide.")
    check_project(data.get("project"), approved)
    with database() as db:
        result = db.execute("""UPDATE jobs SET project=?, revision=revision+1, state=?
            WHERE id=? AND revision=? AND state IN ('brouillon','valide')""",
            (json.dumps(data["project"]), "valide" if approved else "brouillon", job["id"], data["revision"]))
        if result.rowcount != 1:
            raise Problem(409, "Une autre version a été enregistrée. Exporte ton JSON puis recharge la page.")
    return json_response({"revision":data["revision"]+1})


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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["init-admin","run"])
    parser.add_argument("--login", default="admin")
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
    address = urlsplit(ORIGIN)
    with make_server("127.0.0.1", address.port or 8000, application) as server:
        with database() as db:
            db.execute("UPDATE jobs SET state='attente' WHERE state='transcription'")
        threading.Thread(target=worker, daemon=True).start()
        print(f"Atelier VSM · {ORIGIN}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
