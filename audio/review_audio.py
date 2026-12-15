"""Build a private, self-contained audio review from a transcript and its recording."""
import argparse
import base64
import hashlib
import html
import io
import json
from pathlib import Path
import wave

from diarization import decode_audio


def audio_clip(samples, start, end):
    import numpy as np
    left = max(0, round((start - 2) * 16000))
    right = min(len(samples), round((end + 2) * 16000))
    if left >= right:
        raise ValueError("Horodatage hors de l’enregistrement.")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", ""))
        stream.writeframes((np.clip(samples[left:right], -1, 1) * 32767).astype("<i2").tobytes())
    return base64.b64encode(buf.getvalue()).decode("ascii")


def build_review(result, samples):
    items = result["measurement_candidates"]
    rows = []
    for m in items:
        start, end = m["start"], m["end"]
        context = " ".join(result["speaker_segments"][i]["text"] for i in m["group_indices"])
        badge = ("Correction possible" if m["correction_nearby"] else
                 "À vérifier en priorité" if m["review_required"] else "À écouter")
        rows.append(f"""<article><header><strong>{html.escape(m['text'])}</strong>
        <span>{badge}</span></header><small>{start:.2f} – {end:.2f} s ·
        {html.escape(m['speaker'] or 'Intervenant incertain')}</small>
        <p>{html.escape(context)}</p><audio controls preload="none"
        src="data:audio/wav;base64,{audio_clip(samples, start, end)}"></audio></article>""")
    return f"""<!doctype html><html lang="fr"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; media-src data:">
    <title>Atelier VSM · Vérification des mesures</title>
    <style>
    body{{background:#f3f6f5;color:#173439;font:16px/1.45 system-ui;margin:3rem auto;padding:0 1rem;max-width:700px}}
    article{{background:white;border-radius:14px;padding:1.2rem;margin:1rem 0;border:1px solid #d9e2df}}
    header{{display:flex;gap:.6rem;align-items:center;justify-content:space-between;flex-wrap:wrap}}
    strong{{font-size:1.35rem}}span{{color:#764310;background:#fff0cf;padding:.3rem .7rem;border-radius:8px;font-size:.85rem}}
    small{{color:#466469}}audio{{width:100%}}p{{overflow-wrap:anywhere}}
    </style><main><small>ATELIER VSM · {html.escape(result["source_file"])}</small>
    <h1>Vérification des mesures</h1>
    <p>{len(rows)} extrait(s). Comparez chaque valeur à l’enregistrement avant de la reporter.
    Les mesures omises par la transcription peuvent manquer ici.</p>
    <small>Ce fichier contient des extraits audio. Conservez-le en privé.</small>
    {''.join(rows)}</main></html>"""


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("audio", type=Path)
    p.add_argument("transcript", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    result = json.loads(args.transcript.read_text(encoding="utf-8"))
    with args.audio.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != result.get("source_sha256"):
            p.error("La transcription et l’enregistrement ne correspondent pas.")
    if "measurement_candidates" not in result:
        p.error("Relancez la transcription avec la nouvelle version.")
    page = build_review(result, decode_audio(args.audio))
    with args.output.open("x", encoding="utf-8") as out:
        out.write(page)


if __name__ == "__main__":
    main()
