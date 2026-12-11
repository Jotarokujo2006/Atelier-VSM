"""Evaluate the pipeline on SUMM-RE excerpts, optionally against saved baseline predictions."""
import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import unicodedata

from classify_benchmark import classify
from evaluate_diarization import evaluate


def tokenize(text):
    return re.findall(r'[^\W_]+', unicodedata.normalize('NFC', text).casefold())


def distance(a, b):
    prev = list(range(len(b)+1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(cur[-1]+1, prev[j]+1, prev[j-1]+(x != y)))
        prev = cur
    return prev[-1]


def speaker_word_errors(ref, hyp):
    """Concatenated minimum-permutation WER (cpWER), including unknown words."""
    import numpy as np
    from scipy.optimize import linear_sum_assignment
    def group(rows):
        groups = defaultdict(list)
        for row in sorted(rows, key=lambda r: (r['start'], r['end'])):
            groups[row['speaker']].extend(tokenize(row['text']))
        return groups
    a, b = group(ref['words']), group(hyp['speaker_segments'])
    unknown = len(b.pop(None, []))
    refs, hyps = list(a.values()), list(b.values())
    n = max(len(refs), len(hyps))
    refs += [[] for _ in range(n-len(refs))]
    hyps += [[] for _ in range(n-len(hyps))]
    costs = np.array([[distance(x, y) for y in hyps] for x in refs], dtype=int)
    if n:
        i, j = linear_sum_assignment(costs)
        errors = int(costs[i,j].sum()) + unknown
    else:
        errors = unknown
    return errors, sum(map(len, refs))


def write_csv(path, rows):
    if rows:
        with path.open('w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
    elif path.exists():
        path.write_text('', encoding='utf-8')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('dataset', type=Path)
    p.add_argument('--output-dir', type=Path, required=True)
    p.add_argument('--device', choices=['auto','cpu','cuda'], default='cuda')
    p.add_argument('--model', default='small')
    p.add_argument('--beam-size', type=int, default=1)
    p.add_argument('--model-dir', type=Path)
    p.add_argument('--whisper-device', choices=['cpu','cuda'], default='cpu')
    p.add_argument('--known-count', action='store_true', help='Oracle speaker count from reference (separate experiment)')
    p.add_argument('--limit', type=int)
    p.add_argument('--meetings', nargs='+', help='Evaluate only these named recordings')
    p.add_argument('--compare-baseline', type=Path, help='Existing benchmark directory; compare on identical recordings. Reuse speakers unless adaptive diarization is enabled.')
    p.add_argument('--adaptive-diarization', action='store_true', help='Evaluate the upgraded adaptive diarization instead of the original profile')
    args = p.parse_args()
    if args.compare_baseline and args.known_count:
        p.error('--compare-baseline reuses existing speaker counts; do not combine with --known-count')
    refs = sorted(args.dataset.rglob('reference.json'))
    if args.meetings:
        refs = [p for p in refs if str(p.parent.relative_to(args.dataset)) in args.meetings]
        if len(refs) != len(set(args.meetings)):
            p.error('One or more requested recordings were not found')
    if args.limit is not None:
        refs = refs[:args.limit]
    if not refs:
        p.error('No recordings found')
    out = args.output_dir.resolve(); out.mkdir(parents=True, exist_ok=True)
    settings = dict(dataset=str(args.dataset.resolve()), device=args.device, model=args.model, known_count=args.known_count)
    if args.compare_baseline:
        settings['compare_baseline'] = str(args.compare_baseline.resolve())
    if args.adaptive_diarization:
        settings['adaptive_diarization'] = True
    if args.meetings:
        settings['meetings'] = sorted(set(args.meetings))
    if args.beam_size != 1:
        settings['beam_size'] = args.beam_size
    if args.whisper_device != 'cpu':
        settings['whisper_device'] = args.whisper_device
    config = out/'settings.json'
    if config.exists() and json.loads(config.read_text()) != settings:
        p.error('Settings differ from previous run; choose a new output directory')
    config.write_text(json.dumps(settings, indent=2))
    rows, failures = [], []
    versions = ('baseline', 'candidate') if args.compare_baseline else ('baseline',)
    for idx, path in enumerate(refs, 1):
        ref = json.loads(path.read_text(encoding='utf-8'))
        meta = classify(ref); meeting = str(path.parent.relative_to(args.dataset))
        print(f'[{idx}/{len(refs)}] {meeting} ({meta["difficulty"]})', flush=True)
        audio = path.parent/'audio.wav'; root = out/meeting
        common = ['--diarization-device', args.device, '--model', args.model, '--beam-size', str(args.beam_size), '--whisper-device', args.whisper_device, '--cache-dir', str(out/'cache')]
        common += ['--adaptive-diarization' if args.adaptive_diarization else '--no-adaptive-diarization']
        if args.model_dir:
            common += ['--model-dir', str(args.model_dir.resolve())]
        if args.known_count:
            common += ['--num-speakers', str(meta['speakers'])]
        try:
            saved = args.compare_baseline.resolve()/meeting/'baseline'/'audio.json' if args.compare_baseline else None
            if saved is not None and not saved.is_file():
                raise FileNotFoundError(f'Baseline prediction missing: {saved}')
            for version in versions:
                folder = root/version
                result = saved if saved is not None and version == 'baseline' else folder/'audio.json'
                if not result.exists():
                    folder.mkdir(parents=True, exist_ok=True)
                    opts = ['--reuse-speakers', str(saved)] if saved is not None and not args.adaptive_diarization else []
                    cmd = [sys.executable, str(Path(__file__).resolve().parent.parent/'transcribe.py'), str(audio), *common, *opts, '--output-dir', str(folder), '--overwrite']
                    with (folder/'run.log').open('w', encoding='utf-8') as log:
                        subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, check=True)
                hyp = json.loads(result.read_text(encoding='utf-8'))
                der = evaluate(ref['speaker_turns'], hyp['speaker_turns'], ref['start'], ref['end'])
                errors, count = speaker_word_errors(ref, hyp)
                ref_words = tokenize(' '.join(w['text'] for w in sorted(ref['words'], key=lambda w: (w['start'], w['end']))))
                lexical_errors = distance(ref_words, tokenize(hyp['text']))
                detected = len({t['speaker'] for t in hyp['speaker_turns']})
                rows.append(dict(meeting=meeting, version=version, **meta, der_percent=der['der_percent'],
                                 detected_speakers=detected, correct_speaker_count=detected == meta['speakers'],
                                 der_error_seconds=sum(der[k] for k in ('missed_speaker_seconds','false_alarm_speaker_seconds','confused_speaker_seconds')),
                                 reference_speaker_seconds=der['reference_speaker_seconds'], cpwer_percent=100*errors/count if count else None,
                                 word_errors=errors, reference_words=count, wer_percent=100*lexical_errors/len(ref_words) if ref_words else None,
                                 lexical_errors=lexical_errors, lexical_reference_words=len(ref_words),
                                 stage_seconds=hyp['timings_seconds'].get('total_before_export')))
                print(f'  {version}: {detected}/{meta["speakers"]} speakers, WER {100*lexical_errors/len(ref_words):.1f}%, DER {der["der_percent"]:.1f}%, cpWER {100*errors/count:.1f}%' if count and ref_words else f'  {version}: no reference words', flush=True)
        except Exception as exc:
            failures.append(dict(meeting=meeting,error=str(exc))); print(f'  FAILED: {exc}', flush=True)
            # Keep partial output for diagnostics, but exclude incomplete pairs from comparisons.
            rows = [r for r in rows if r['meeting'] != meeting]
        write_csv(out/'results.csv', rows)
        (out/'failures.json').write_text(json.dumps(failures, indent=2))
        summary = []
        for version in versions:
            for level in ('all','easy','medium','hard'):
                batch = [r for r in rows if r['version']==version and (level=='all' or r['difficulty']==level)]
                if not batch: continue
                n = sum(r['reference_words'] for r in batch)
                lexical_n = sum(r['lexical_reference_words'] for r in batch)
                summary.append(dict(version=version,difficulty=level,recordings=len(batch),
                                    correct_speaker_counts=sum(r['correct_speaker_count'] for r in batch),
                                    der_percent=100*sum(r['der_error_seconds'] for r in batch)/sum(r['reference_speaker_seconds'] for r in batch),
                                    wer_percent=100*sum(r['lexical_errors'] for r in batch)/lexical_n if lexical_n else None,
                                    cpwer_percent=100*sum(r['word_errors'] for r in batch)/n if n else None))
        write_csv(out/'summary.csv', summary)
    print(f'Reports: {out}; failed recordings: {len(failures)}')
    return int(bool(failures))


if __name__ == '__main__':
    raise SystemExit(main())
