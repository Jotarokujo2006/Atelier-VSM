"""Prepare small mono French meeting benchmarks from manually annotated SUMM-RE.

Use a separate environment with datasets, av and numpy. No training split.
"""
import argparse
from collections import defaultdict
from io import BytesIO
import json
from pathlib import Path
import re
import wave

RATE = 16000
CORPUS = 'linagora/SUMM-RE'


def decode_track(audio, stop):
    import av
    import numpy as np
    source = BytesIO(audio['bytes']) if audio.get('bytes') is not None else audio['path']
    chunks = []
    resampler = av.AudioResampler(format='fltp', layout='mono', rate=RATE)
    count = 0
    limit = round(stop * RATE)
    with av.open(source) as container:
        for frame in container.decode(audio=0):
            for part in resampler.resample(frame):
                chunk = part.to_ndarray().reshape(-1)
                chunks.append(chunk)
                count += len(chunk)
            if count >= limit:
                break
        else:
            chunks.extend(part.to_ndarray().reshape(-1) for part in resampler.resample(None))
    return np.concatenate(chunks).astype(np.float32)[:limit] if chunks else np.empty(0, np.float32)


def write_meeting(output, meeting, records, seconds, split, revision):
    import numpy as np
    if not re.fullmatch(r'[A-Za-z0-9_-]+', meeting):
        raise ValueError('Invalid meeting ID')
    # Keep only the common recorded interval on all microphone tracks.
    n = min(len(samples) for _, _, samples in records)
    n = min(n, round(seconds * RATE))
    if n <= 0:
        raise ValueError('Empty recording')
    duration = n / RATE
    mixed = np.mean([samples[:n] for _, _, samples in records], axis=0)
    peak = float(np.max(np.abs(mixed)))
    if not np.isfinite(peak) or peak <= 0:
        raise ValueError('Invalid or silent audio')
    mixed *= .95 / peak
    turns, words = [], []
    for speaker, segments, _ in records:
        for seg in segments:
            a, b = max(0., float(seg['start'])), min(duration, float(seg['end']))
            if b <= a:
                continue
            complete_words = [w for w in (seg.get('words') or []) if 0 <= float(w['start']) < float(w['end']) <= duration]
            # Word references exclude words cut by the excerpt boundary.
            for w in complete_words:
                words.append(dict(start=float(w['start']), end=float(w['end']), speaker=speaker, text=w['word']))
            turns.append(dict(start=a, end=b, speaker=speaker, text=' '.join(w['word'] for w in complete_words)))
    if not turns:
        raise ValueError('No reference speech in excerpt')
    turns.sort(key=lambda r: (r['start'], r['end'], r['speaker']))
    words.sort(key=lambda r: (r['start'], r['end'], r['speaker']))
    folder = output / meeting
    folder.mkdir(parents=True, exist_ok=False)
    with wave.open(str(folder / 'audio.wav'), 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes((np.clip(mixed, -1, 1) * 32767).astype('<i2').tobytes())
    reference = dict(source_file='audio.wav', corpus=CORPUS, revision=revision, split=split,
                     meeting_id=meeting, license='CC BY-SA 4.0', start=0., end=duration,
                     speaker_turns=turns, words=words, speakers=sorted({r['speaker'] for r in turns}),
                     note='Mono mixture of individual microphone tracks; reference from manually corrected corpus; timing boundaries are approximate.')
    (folder / 'reference.json').write_text(json.dumps(reference, ensure_ascii=False, indent=2), encoding='utf-8')
    (folder / 'reference.txt').write_text('\n'.join(f"[{r['start']:.2f}–{r['end']:.2f}] {r['speaker']}: {r['text']}" for r in turns)+'\n', encoding='utf-8')
    print(f'{meeting}: {duration:.1f}s, {len(reference["speakers"])} speakers, {folder}', flush=True)


def main():
    from datasets import Audio, load_dataset
    from huggingface_hub import HfApi
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('output', type=Path)
    p.add_argument('--split', choices=['dev', 'test'], default='dev')
    p.add_argument('--meetings', type=int, default=3)
    p.add_argument('--seconds', type=float, default=90)
    p.add_argument('--revision', default=None)
    args = p.parse_args()
    if args.meetings < 1 or args.seconds <= 0:
        p.error('Positive meeting count and excerpt duration required')
    revision = args.revision or HfApi().dataset_info(CORPUS).sha
    url = f'hf://datasets/{CORPUS}@{revision}/data/{args.split}/*.parquet'
    metadata = load_dataset('parquet', data_files={args.split: url}, split=args.split,
                            streaming=True, columns=['meeting_id', 'speaker_id'])
    groups = defaultdict(set)
    for row in metadata:
        groups[row['meeting_id']].add(str(row['speaker_id']))
    selected = [m for m, speakers in sorted(groups.items()) if len(speakers) >= 3][:args.meetings]
    if not selected:
        raise RuntimeError('No eligible meetings')
    print(f'Revision {revision}; selected {selected}', flush=True)
    for meeting in selected:
        if (args.output / meeting).exists():
            raise FileExistsError(f'Choose a new output path: {args.output / meeting}')
    data = load_dataset('parquet', data_files={args.split: url}, split=args.split, streaming=True,
                        filters=[('meeting_id', 'in', selected)], columns=['meeting_id', 'speaker_id', 'audio', 'segments'])
    data = data.cast_column('audio', Audio(decode=False))
    pending = defaultdict(dict)
    for row in data:
        meeting, speaker = row['meeting_id'], str(row['speaker_id'])
        if meeting not in selected:
            continue
        print(f'Decoding {meeting} / {speaker}', flush=True)
        pending[meeting][speaker] = (speaker, row['segments'], decode_track(row['audio'], args.seconds))
        if set(pending[meeting]) == groups[meeting]:
            write_meeting(args.output, meeting, list(pending.pop(meeting).values()), args.seconds, args.split, revision)
            selected.remove(meeting)
            if not selected:
                break
    if selected:
        raise RuntimeError(f'Incomplete microphone groups: {selected}')


if __name__ == '__main__':
    main()
