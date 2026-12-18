from copy import deepcopy
from http.client import IncompleteRead
import json
import os
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

from extraction_structuree import PROMPT, SCHEMA, build_project, prepare_transcript
from verification_vsm import build_review


GROQ_URL = "https://api.groq.com/openai/v1"
GROQ_ENDPOINT = GROQ_URL + "/chat/completions"
GROQ_MODEL = "openai/gpt-oss-120b"


def clean_groq_key(key):
    key = key.strip()
    if not key:
        raise RuntimeError("Clé absente. Aucun envoi.")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", key):
        raise RuntimeError("Clé Groq invalide. Coller uniquement la clé, sans guillemets, espaces ni préfixe Bearer.")
    return key


def groq_format():
    schema = deepcopy(SCHEMA)
    fact = schema["properties"]["faits"]["items"]
    fields = fact["properties"]
    fact["required"] = list(fields)
    fields["valeur"] = {"anyOf": [{"type": t} for t in ("number", "string", "null")]}
    fields["sources"].pop("minItems", None)
    fields["preuve"].pop("minLength", None)
    return {"type": "json_schema", "json_schema": {"name": "faits_vsm", "strict": True, "schema": schema}}


class GroqConnectionError(RuntimeError):
    pass


class GroqError(RuntimeError):
    def __init__(self, status, details, retry_format=False):
        self.retry_format = retry_format
        super().__init__(f"Groq HTTP {status}. {details}")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def send_groq(request):
    request.add_header("User-Agent", "Atelier-VSM/1.0")
    try:
        return build_opener(NoRedirect()).open(request, timeout=180)
    except HTTPError as exc:
        reasons = {
            400: "Vérifier le modèle et le format de la demande.",
            401: "Clé API absente ou refusée.",
            403: "Accès refusé.",
            413: "Transcription trop longue pour ce compte.",
            429: "Limite de requêtes ou de jetons atteinte. Réessayer plus tard.",
        }
        try:
            data = json.loads(exc.read(65536))
            error = data.get("error") if isinstance(data, dict) else None
        except (ValueError, OSError):
            error = None
        finally:
            exc.close()
        error = error if isinstance(error, dict) else {}
        fields = [error.get(k) for k in ("code", "type", "param", "message")]
        detail = " ".join(v for v in fields if isinstance(v, str))
        key = request.get_header("Authorization", "").removeprefix("Bearer ")
        if key:
            detail = detail.replace(key, "[masqué]")
        detail = re.sub(r"(?i)(?:gsk_|bearer\s+)\S+", "[masqué]", detail)
        detail = " ".join(detail.split())[:350]
        retry = exc.code == 400 and bool(re.search(
            r"json_validate_failed|json generation|generate json|response_format|json.schema|schema validation|reasoning_effort|include_reasoning",
            detail, re.I))
        raise GroqError(exc.code, detail or reasons.get(exc.code, "Requête refusée."), retry) from None
    except (URLError, OSError):
        raise GroqConnectionError("Connexion à api.groq.com impossible. Vérifier Internet, le DNS et le proxy.") from None


class InvalidCompletion(RuntimeError):
    pass


def parse_facts(choice, groq=False):
    if not isinstance(choice, dict) or not isinstance(choice.get("message"), dict):
        raise InvalidCompletion("Réponse sans message.")
    if choice.get("done_reason", choice.get("finish_reason")) == "length":
        raise InvalidCompletion("Réponse tronquée par la limite de jetons. Aucun score calculé.")
    content = choice["message"].get("content")
    if not isinstance(content, str) or not content.strip():
        raise InvalidCompletion("Le modèle a renvoyé une réponse vide.")
    if groq:
        content = re.sub(r"^\s*\x60{3}(?:json)?\s*|\s*\x60{3}\s*$", "", content, flags=re.I)
    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise InvalidCompletion(f"Réponse JSON illisible à la position {exc.pos}.") from None
    facts = data.get("faits") if isinstance(data, dict) else None
    if not isinstance(facts, list) or not all(isinstance(f, dict) for f in facts):
        raise InvalidCompletion("La réponse ne contient pas une liste d'objets dans le champ faits.")
    return facts


def groq_completion(payload, headers, diagnostics=None):
    def send(body, attempt):
        request = Request(GROQ_ENDPOINT, headers=headers, data=json.dumps(body, ensure_ascii=False).encode())
        with send_groq(request) as response:
            try:
                result = json.load(response)
            except (OSError, IncompleteRead):
                raise GroqConnectionError("Connexion interrompue pendant la réponse de Groq.") from None
            except ValueError:
                raise InvalidCompletion("Groq a renvoyé une réponse HTTP sans JSON valide.") from None
        choices = result.get("choices") if isinstance(result, dict) else None
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise InvalidCompletion("Réponse Groq sans résultat.")
        choice = choices[0]
        if diagnostics:
            usage = result.get("usage") or {}
            record = {"model": result.get("model"), "finish_reason": choice.get("finish_reason"),
                      "content": choice["message"].get("content") if isinstance(choice.get("message"), dict) else None,
                      "tokens": {k: usage.get(k) for k in ("prompt_tokens", "completion_tokens")}}
            key = headers["Authorization"].removeprefix("Bearer ")
            serialized = json.dumps(record, ensure_ascii=False, indent=2).replace(key, "[masqué]")
            Path(diagnostics).with_name(f"reponse_groq_{attempt}.json").write_text(serialized, encoding="utf8")
        return parse_facts(choice, groq=True)

    if payload["model"] != GROQ_MODEL:
        return send(payload, 1)
    strict = dict(payload, response_format=groq_format(), reasoning_effort="low", include_reasoning=False,
                  max_completion_tokens=5200, temperature=0)
    strict["messages"] = deepcopy(payload["messages"])
    strict["messages"][0]["content"] += (
        "\nUtilise une chaîne vide pour les champs texte sans objet et [] pour etapes hors ordre. "
        "Chaque fait exige une citation exacte courte et au moins un identifiant source. "
        "N'émets chaque fait qu'une fois, sans répéter les champs absents.")
    fallback = dict(payload, messages=deepcopy(payload["messages"]), max_completion_tokens=5200,
                    temperature=0, reasoning_effort="low")
    fallback.pop("response_format", None)
    try:
        return send(strict, 1)
    except InvalidCompletion as exc:
        print(f"Groq : {exc} Second essai en JSON compact.", flush=True)
    except GroqError as exc:
        if not exc.retry_format:
            raise
        if "reasoning_effort" in str(exc).lower():
            fallback.pop("reasoning_effort", None)
        print("Groq : format structuré refusé. Second essai en texte JSON.", flush=True)
    fallback["messages"][0]["content"] += (
        "\nRéponds uniquement en JSON compact sans balisage. Omets les propriétés facultatives inutiles. "
        "Utilise des citations brèves. Objet attendu avec la clé faits. Schéma : "
        + json.dumps(SCHEMA, ensure_ascii=False))
    return send(fallback, 2)


def request_meeting(rows, model, engine, diagnostics=None, *, groq_key=None):
    messages = [
        {"role": "system", "content": PROMPT + """
Lis toute la reunion avant de repondre. Identifie d'abord le parcours et les roles.
Utilise les memes noms de postes dans tous les faits. Lis les corrections jusqu'a la fin.
Emets un fait ordre avec la sequence des postes explicitement prononces.
Pour les flux, identifie les deux extremites par leur role ou leur poste.
Utilise seulement les citations et identifiants du releve complet."""},
        {"role": "user", "content": json.dumps([
            {"id": i, "text": row["text"]} for i, row in enumerate(rows, 1)
        ], ensure_ascii=False)},
    ]
    headers = {"Content-Type": "application/json"}
    payload = {"model": model, "messages": messages, "stream": False}
    if engine == "global":
        endpoint = "http://127.0.0.1:11434/api/chat"
        payload.update(format=SCHEMA, think=False, options={
            "temperature": 0, "num_ctx": 16384, "num_predict": 6000})
    else:
        endpoint = GROQ_URL if groq_key is not None else os.environ.get("VSM_API_URL", "")
        key = groq_key if groq_key is not None else os.environ.get("VSM_API_KEY", "")
        parsed = urlsplit(endpoint)
        if parsed.scheme != "https" or not parsed.hostname or not key or not model:
            raise RuntimeError("Configurer VSM_API_URL (HTTPS), VSM_API_KEY et VSM_API_MODEL.")
        endpoint = endpoint.rstrip("/") + "/chat/completions"
        if endpoint == GROQ_ENDPOINT:
            key = clean_groq_key(key)
            messages[0]["content"] += (
                "\nCite un passage continu sans points de suspension. Pour un acteur, cite le poste, "
                "le nom et le verbe qui établit la responsabilité. Pour une attente, cite sa durée. "
                "Distingue les stocks, les attentes et les transferts entre deux postes.")
        headers["Authorization"] = "Bearer " + key
        payload.update(response_format={"type": "json_object"})
        if endpoint != GROQ_ENDPOINT or model != GROQ_MODEL:
            messages[0]["content"] += "\nRetourne un objet JSON avec la cle faits. Schema: " + json.dumps(SCHEMA)
    try:
        if endpoint == GROQ_ENDPOINT:
            return groq_completion(payload, headers, diagnostics)
        request = Request(endpoint, headers=headers, data=json.dumps(payload).encode())
        with urlopen(request, timeout=600) as response:
            result = json.load(response)
        choice = result if engine == "global" else result["choices"][0]
        return parse_facts(choice)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Réponse JSON illisible à la position {exc.pos}.") from None
    except KeyError as exc:
        raise RuntimeError(f"Champ manquant dans la réponse : {exc.args[0]}.") from None
    except (URLError, OSError, ValueError, TypeError, IndexError) as exc:
        raise RuntimeError(f"Extraction de la réunion entière indisponible ({type(exc).__name__}).") from exc


def extract(transcript, model, engine, diagnostics=None, progress=None, *, allow_guesses=False, groq_key=None):
    started = time.perf_counter()
    prepared = prepare_transcript(transcript)
    rows = prepared.get("speaker_segments") or prepared.get("segments") or []
    if not rows:
        raise ValueError("La transcription est vide.")
    if engine == "global" and sum(len(r["text"]) for r in rows) > 16000:
        raise RuntimeError("Réunion trop longue pour le contexte local configuré. Utiliser le mode par blocs.")
    if progress:
        progress(0, "Lecture de la réunion entière")
    facts = request_meeting(rows, model, engine, diagnostics=diagnostics, groq_key=groq_key)
    project, notes, grounded = build_project(prepared, facts, allow_guesses=allow_guesses)
    if diagnostics:
        Path(diagnostics).write_text(json.dumps({
            "mode": "llm", "engine": engine, "model": model, "source_segments": rows,
            "chunks": [{"facts": facts}], "project": project, "notes": notes,
            "grounded": grounded, "verification": build_review(project, grounded, rows, notes),
            "seconds": round(time.perf_counter() - started, 3),
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    if progress:
        progress(1, "Réunion analysée")
    return project, notes
