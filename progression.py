import json
import math
import re


STAGES = {
    'audio_hash': (6, 'Lecture du fichier'), 'audio_decode': (7, 'Décodage audio'),
    'whisper_imports': (8, 'Chargement du transcripteur'),
    'whisper_model_loading': (9, 'Chargement du modèle audio'),
    'transcription_inference': (12, 'Transcription'),
    'diarization_total': (33, 'Identification des voix'),
    'diarization_imports': (33, 'Chargement de la détection des voix'),
    'diarization_model_loading': (34, 'Chargement du modèle de voix'),
    'diarization_inference': (35, 'Identification des voix'),
    'recovery_model_loading': (40, 'Chargement de la récupération audio'),
    'recovery_inference': (41, 'Récupération des passages manquants'),
    'forced_word_alignment': (43, 'Alignement des mots'),
    'speaker_word_alignment': (44, 'Attribution des voix'),
    'reuse_saved_results': (10, 'Lecture de la transcription conservée')}


def audio_progress(line):
    match = re.fullmatch(r'Starting ([a-z_]+)\.', line.strip())
    if match:
        return STAGES.get(match[1])
    if line.startswith('@@VSM_PROGRESS '):
        try:
            event = json.loads(line[len('@@VSM_PROGRESS '):])
            fraction = float(event['fraction'])
            if event.get('stage') == 'transcription' and math.isfinite(fraction) and 0 <= fraction <= 1:
                return 12 + int(20 * fraction), 'Transcription'
        except (ValueError, KeyError, TypeError):
            pass
    return None


def follow_audio_log(path, stop, callback):
    offset, buffer = 0, b''
    while True:
        try:
            with path.open('rb') as stream:
                stream.seek(offset)
                data = stream.read()
                offset = stream.tell()
            buffer += data
            while b'\n' in buffer:
                line, buffer = buffer.split(b'\n', 1)
                update = audio_progress(line.decode('utf-8', 'replace').strip())
                if update:
                    callback(*update)
            buffer = buffer[-65536:]
        except FileNotFoundError:
            pass
        if stop.is_set():
            break
        stop.wait(0.3)
