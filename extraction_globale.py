import json
import os
from pathlib import Path
import time
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from extraction_structuree import PROMPT, SCHEMA, build_project, prepare_transcript
from verification_vsm import build_review


def request_meeting(rows, model, engine):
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
        endpoint = os.environ.get("VSM_API_URL", "")
        key = os.environ.get("VSM_API_KEY", "")
        parsed = urlsplit(endpoint)
        if parsed.scheme != "https" or not parsed.hostname or not key or not model:
            raise RuntimeError("Configurer VSM_API_URL (HTTPS), VSM_API_KEY et VSM_API_MODEL.")
        endpoint = endpoint.rstrip("/") + "/chat/completions"
        headers["Authorization"] = "Bearer " + key
        payload.update(response_format={"type": "json_object"})
        messages[0]["content"] += "\nRetourne un objet JSON avec la cle faits. Schema: " + json.dumps(SCHEMA)
    request = Request(endpoint, headers=headers, data=json.dumps(payload).encode())
    try:
        with urlopen(request, timeout=600) as response:
            result = json.load(response)
        choice = result if engine == "global" else result["choices"][0]
        if choice.get("done_reason", choice.get("finish_reason")) == "length":
            raise ValueError("Réponse tronquée")
        facts = json.loads(choice["message"]["content"])["faits"]
        if not isinstance(facts, list) or not all(isinstance(f, dict) for f in facts):
            raise ValueError("Faits invalides")
        return facts
    except (URLError, OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        raise RuntimeError(f"Extraction de la réunion entière indisponible ({type(exc).__name__}).") from exc


def extract(transcript, model, engine, diagnostics=None, progress=None, *, allow_guesses=False):
    started = time.perf_counter()
    prepared = prepare_transcript(transcript)
    rows = prepared.get("speaker_segments") or prepared.get("segments") or []
    if not rows:
        raise ValueError("La transcription est vide.")
    if engine == "global" and sum(len(r["text"]) for r in rows) > 16000:
        raise RuntimeError("Réunion trop longue pour le contexte local configuré. Utiliser le mode par blocs.")
    if progress:
        progress(0, "Lecture de la réunion entière")
    facts = request_meeting(rows, model, engine)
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
