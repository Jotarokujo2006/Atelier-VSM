"""Tune automatic Pyannote VBx clustering on annotated development audio.

No speaker counts or reference annotations are passed to the model. Cache
segmentation and embeddings in memory for each recording across the sweep.
"""
import argparse
import csv
import hashlib
from itertools import product
from functools import partial
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from diarization import decode_audio
from evaluate_diarization import evaluate


def turns(annotation):
    return sorted((dict(start=float(t.start), end=float(t.end), speaker=str(s))
                   for t, _, s in annotation.itertracks(yield_label=True)),
                  key=lambda t: (t['start'], t['end'], t['speaker']))


def write_csv(path, rows):
    with path.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('dataset', type=Path)
    p.add_argument('--meetings', nargs='+', required=True)
    p.add_argument('--thresholds', nargs='+', type=float, default=[0.60, 0.50, 0.55, 0.65])
    p.add_argument('--fa', nargs='+', type=float, default=[0.07])
    p.add_argument('--fb', nargs='+', type=float, default=[0.80])
    p.add_argument('--min-active-ratios', nargs='+', type=float, default=[0.20], help='Minimum clean speech fraction used for clustering')
    p.add_argument('--profiles-from', nargs='+', type=Path, help='Use the lowest-DER configuration from prior development summaries, plus baseline')
    p.add_argument('--profiles', nargs='+', help='Explicit profiles as threshold,fa,fb,ratio (no Cartesian product)')
    p.add_argument('--model-path', type=Path, help='Local cached Community-1 model directory')
    p.add_argument('--batch-size', type=int, default=1)
    p.add_argument('--threads', type=int, default=4)
    p.add_argument('--feature-cache', type=Path, help='Optional local cache for fixed model segmentation and embeddings (do not share)')
    p.add_argument('--device', choices=['auto', 'cpu', 'cuda'], default='auto')
    p.add_argument('--output-dir', type=Path, required=True)
    args = p.parse_args()
    if any(not 0.5 <= t <= 0.8 for t in args.thresholds):
        p.error('Community-1 VBx threshold must be between 0.5 and 0.8')
    if any(not 0.01 <= v <= 0.5 for v in args.fa) or any(not 0.01 <= v <= 15 for v in args.fb):
        p.error('VBx Fa must be 0.01–0.5 and Fb 0.01–15')
    if any(not 0.03 <= v <= 0.2 for v in args.min_active_ratios):
        p.error('Minimum active ratio must be 0.03–0.20')
    if min(args.batch_size, args.threads) < 1:
        p.error('Batch size and threads must be positive')
    profiles = list(dict.fromkeys(product(args.thresholds, args.fa, args.fb, args.min_active_ratios)))
    if args.profiles:
        if args.profiles_from:
            p.error('Choose --profiles or --profiles-from')
        try:
            profiles = list(dict.fromkeys(tuple(float(x) for x in profile.split(',')) for profile in args.profiles))
            if any(len(v) != 4 for v in profiles) or any(not (0.5 <= t <= .8 and .01 <= fa <= .5 and .01 <= fb <= 15 and .03 <= r <= .2) for t, fa, fb, r in profiles):
                raise ValueError('Invalid profile bounds')
        except ValueError as exc:
            p.error(f'Expected threshold,fa,fb,ratio: {exc}')
    if args.profiles_from:
        candidates = []
        tuning_meetings = None
        for path in args.profiles_from:
            settings_path = path.parent / 'settings.json'
            if settings_path.is_file():
                settings = json.loads(settings_path.read_text())
                current = set(settings['meetings'])
                if tuning_meetings is not None and current != tuning_meetings:
                    p.error('Development summaries must use the same recordings')
                tuning_meetings = current
            with path.open(newline='', encoding='utf-8') as stream:
                candidates.extend(csv.DictReader(stream))
        if not candidates or len({int(r['recordings']) for r in candidates}) != 1:
            p.error('Development summary must contain a complete paired comparison')
        if tuning_meetings is not None and int(candidates[0]['recordings']) != len(tuning_meetings):
            p.error('Development grid has not finished')
        if tuning_meetings is not None and tuning_meetings.intersection(args.meetings):
            p.error('Validation recordings must be distinct from tuning recordings')
        # Speaker-count accuracy is an explicit product goal. Among profiles
        # within 0.5 DER percentage points of the best, prefer exact counts.
        best_der = min(float(r['der_percent']) for r in candidates)
        shortlist = [r for r in candidates if float(r['der_percent']) <= best_der + 0.5]
        best = min(shortlist, key=lambda r: (-int(r['correct_speaker_counts']), float(r['der_percent']),
                   abs(float(r['threshold'])-0.60) + abs(float(r['fa'])-0.07) + abs(float(r['fb'])-0.80) + abs(float(r.get('min_active_ratio', 0.20))-0.20)))
        chosen = tuple(float(best[k]) for k in ('threshold', 'fa', 'fb')) + (float(best.get('min_active_ratio', 0.20)),)
        profiles = list(dict.fromkeys([(0.60, 0.07, 0.80, 0.20), chosen]))
        print(f'Frozen development profile: {chosen}', flush=True)
    meetings = list(dict.fromkeys(args.meetings))
    for meeting in meetings:
        if not (args.dataset / meeting / 'audio.wav').is_file() or not (args.dataset / meeting / 'reference.json').is_file():
            p.error(f'Missing recording or reference: {meeting}')
    out = args.output_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    settings = dict(dataset=str(args.dataset.resolve()), meetings=meetings, profiles=[list(v[:3]) if v[3] == 0.20 and all(p[3] == 0.20 for p in profiles) else list(v) for v in profiles], device=args.device, batch_size=args.batch_size, threads=args.threads, model_path=str(args.model_path) if args.model_path else None)
    config = out / 'settings.json'
    if config.exists() and json.loads(config.read_text()) != settings:
        p.error('Settings changed; choose a new output directory')
    config.write_text(json.dumps(settings, indent=2))

    os.environ.setdefault('PYANNOTE_METRICS_ENABLED', '0')
    import torch
    import numpy as np
    from pyannote.core import SlidingWindow, SlidingWindowFeature
    torch.set_num_threads(args.threads)
    from pyannote.audio import Pipeline
    from pyannote.audio.utils.reproducibility import fix_reproducibility
    device = torch.device(('cuda' if torch.cuda.is_available() else 'cpu') if args.device == 'auto' else args.device)
    pipeline = Pipeline.from_pretrained(str(args.model_path) if args.model_path else 'pyannote/speaker-diarization-community-1', token=os.environ.get('HF_TOKEN'))
    pipeline.segmentation_batch_size = pipeline.embedding_batch_size = args.batch_size
    pipeline.to(device)
    fix_reproducibility(device)
    # This flag enables pyannote's built-in feature cache for hyperparameter
    # optimization; it does not train or update the neural network weights.
    pipeline.training = True
    original_filter = pipeline.clustering.filter_embeddings
    if args.feature_cache:
        args.feature_cache.mkdir(parents=True, exist_ok=True)
    rows = []
    for index, meeting in enumerate(meetings, 1):
        print(f'[{index}/{len(meetings)}] {meeting}', flush=True)
        folder = out / meeting
        folder.mkdir(exist_ok=True)
        audio = args.dataset / meeting / 'audio.wav'
        ref = json.loads((audio.parent / 'reference.json').read_text())
        file = None
        feature_path = None
        if args.feature_cache and pipeline._segmentation.model.specifications.powerset:
            with audio.open('rb') as stream:
                audio_hash = hashlib.file_digest(stream, 'sha256').hexdigest()
            identity = json.dumps([audio_hash, str(args.model_path.resolve()) if args.model_path else 'community-1', str(device), args.batch_size, args.threads, torch.__version__])
            feature_path = args.feature_cache / (hashlib.sha256(identity.encode()).hexdigest() + '.npz')
        for threshold, fa, fb, ratio in profiles:
            suffix = '' if ratio == 0.20 else f'_ratio_{ratio:.3f}'
            dest = folder / f'threshold_{threshold:.3f}_fa_{fa:.3f}_fb_{fb:.3f}{suffix}.json'
            if dest.exists():
                result = json.loads(dest.read_text())
            else:
                if file is None:
                    file = pipeline.prepare_one({'waveform': torch.from_numpy(decode_audio(audio)).unsqueeze(0), 'sample_rate': 16000, 'uri': meeting})
                    if feature_path is not None and feature_path.exists():
                        with np.load(feature_path, allow_pickle=False) as cache:
                            window = SlidingWindow(start=float(cache['start']), duration=float(cache['duration']), step=float(cache['step']))
                            file[pipeline.CACHED_SEGMENTATION] = SlidingWindowFeature(cache['segmentation'], window)
                            file['training_cache/embeddings'] = {'embeddings': cache['embeddings']}
                pipeline.clustering.threshold = threshold
                pipeline.clustering.Fa = fa
                pipeline.clustering.Fb = fb
                pipeline.clustering.filter_embeddings = partial(original_filter, min_active_ratio=ratio)
                start = time.monotonic()
                prediction = pipeline.apply(file)
                if device.type == 'cuda':
                    torch.cuda.synchronize()
                if feature_path is not None and not feature_path.exists() and 'training_cache/embeddings' in file:
                    segmentation = file[pipeline.CACHED_SEGMENTATION]
                    window = segmentation.sliding_window
                    temporary = feature_path.with_suffix('.tmp.npz')
                    np.savez_compressed(temporary, segmentation=segmentation.data,
                                        embeddings=file['training_cache/embeddings']['embeddings'],
                                        start=window.start, duration=window.duration, step=window.step)
                    temporary.replace(feature_path)
                result = dict(source_file=audio.name, threshold=threshold, fa=fa, fb=fb, min_active_ratio=ratio,
                              speaker_turns=turns(prediction.speaker_diarization),
                              exclusive_turns=turns(prediction.exclusive_speaker_diarization),
                              seconds=round(time.monotonic() - start, 3))
                dest.write_text(json.dumps(result, ensure_ascii=False, indent=2))
            score = evaluate(ref['speaker_turns'], result['speaker_turns'], ref['start'], ref['end'])
            expected = len({t['speaker'] for t in ref['speaker_turns']})
            detected = len({t['speaker'] for t in result['speaker_turns']})
            error = sum(score[k] for k in ('missed_speaker_seconds', 'false_alarm_speaker_seconds', 'confused_speaker_seconds'))
            rows.append(dict(meeting=meeting, threshold=threshold, fa=fa, fb=fb, min_active_ratio=ratio, expected=expected, detected=detected,
                             der_percent=score['der_percent'], error_seconds=error,
                             reference_seconds=score['reference_speaker_seconds'], seconds=result['seconds']))
            print(f'  threshold {threshold:.2f}, Fa {fa:.2f}, Fb {fb:.2f}, ratio {ratio:.2f}: {detected}/{expected} speakers, DER {score["der_percent"]:.2f}% ({result["seconds"]:.1f}s)', flush=True)
        write_csv(out / 'results.csv', rows)
        summary = []
        for threshold, fa, fb, ratio in profiles:
            batch = [r for r in rows if (r['threshold'], r['fa'], r['fb'], r['min_active_ratio']) == (threshold, fa, fb, ratio)]
            summary.append(dict(threshold=threshold, fa=fa, fb=fb, min_active_ratio=ratio, recordings=len(batch), correct_speaker_counts=sum(r['expected'] == r['detected'] for r in batch),
                                der_percent=100 * sum(r['error_seconds'] for r in batch) / sum(r['reference_seconds'] for r in batch)))
        write_csv(out / 'summary.csv', summary)
    print(json.dumps(sorted(summary, key=lambda r: r['der_percent']), indent=2))
    print('Development-set comparison only; validate the chosen threshold on separate recordings.')


if __name__ == '__main__':
    main()
