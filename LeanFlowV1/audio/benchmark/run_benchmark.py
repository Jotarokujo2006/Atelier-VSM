"""Evaluate the baseline pipeline on SUMM-RE excerpts."""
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
    p.add_argument('--whisper-device', choices=['cpu','cuda'], default='cpu')
    p.add_argument('--known-count', action='store_true', help='Oracle speaker count from reference (separate experiment)')
    p.add_argument('--limit', type=int)
    args = p.parse_args()
    refs = sorted(args.dataset.rglob('reference.json'))
    if args.limit is not None:
        refs = refs[:args.limit]
    if not refs:
        p.error('No recordings found')
    out = args.output_dir.resolve(); out.mkdir(parents=True, exist_ok=True)
    settings = dict(dataset=str(args.dataset.resolve()), device=args.device, model=args.model, known_count=args.known_count)
    if args.whisper_device != 'cpu':
        settings['whisper_device'] = args.whisper_device
    config = out/'settings.json'
    if config.exists() and json.loads(config.read_text()) != settings:
        p.error('Settings differ from previous run; choose a new output directory')
    config.write_text(json.dumps(settings, indent=2))
    rows, failures = [], []
    for idx, path in enumerate(refs, 1):
        ref = json.loads(path.read_text(encoding='utf-8'))
        meta = classify(ref); meeting = str(path.parent.relative_to(args.dataset))
        print(f'[{idx}/{len(refs)}] {meeting} ({meta["difficulty"]})', flush=True)
        audio = path.parent/'audio.wav'; root = out/meeting
        common = ['--diarization-device', args.device, '--model', args.model, '--whisper-device', args.whisper_device, '--cache-dir', str(out/'cache')]
        if args.known_count:
            common += ['--num-speakers', str(meta['speakers'])]
        try:
            for version, opts, timeline in [('baseline', [], 'speaker_turns')]:
                folder = root/version; folder.mkdir(parents=True, exist_ok=True)
                result = folder/'audio.json'
                if not result.exists():
                    cmd = [sys.executable, str(Path(__file__).resolve().parent.parent/'transcribe.py'), str(audio), *common, *opts, '--output-dir', str(folder), '--overwrite']
                    with (folder/'run.log').open('w', encoding='utf-8') as log:
                        subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, check=True)
                hyp = json.loads(result.read_text(encoding='utf-8'))
                der = evaluate(ref['speaker_turns'], hyp[timeline], ref['start'], ref['end'])
                errors, count = speaker_word_errors(ref, hyp)
                rows.append(dict(meeting=meeting, version=version, **meta, der_percent=der['der_percent'],
                                 der_error_seconds=sum(der[k] for k in ('missed_speaker_seconds','false_alarm_speaker_seconds','confused_speaker_seconds')),
                                 reference_speaker_seconds=der['reference_speaker_seconds'], cpwer_percent=100*errors/count if count else None,
                                 word_errors=errors, reference_words=count, stage_seconds=hyp['timings_seconds'].get('total_before_export')))
                print(f'  {version}: DER {der["der_percent"]:.1f}%, cpWER {100*errors/count:.1f}%' if count else f'  {version}: no reference words', flush=True)
        except Exception as exc:
            failures.append(dict(meeting=meeting,error=str(exc))); print(f'  FAILED: {exc}', flush=True)
            # Keep partial output for diagnostics, but exclude incomplete pairs from comparisons.
            rows = [r for r in rows if r['meeting'] != meeting]
        write_csv(out/'results.csv', rows)
        (out/'failures.json').write_text(json.dumps(failures, indent=2))
        summary = []
        for version in ('baseline',):
            for level in ('all','easy','medium','hard'):
                batch = [r for r in rows if r['version']==version and (level=='all' or r['difficulty']==level)]
                if not batch: continue
                n = sum(r['reference_words'] for r in batch)
                summary.append(dict(version=version,difficulty=level,recordings=len(batch),
                                    der_percent=100*sum(r['der_error_seconds'] for r in batch)/sum(r['reference_speaker_seconds'] for r in batch),
                                    cpwer_percent=100*sum(r['word_errors'] for r in batch)/n if n else None))
        write_csv(out/'summary.csv', summary)
    print(f'Reports: {out}; failed recordings: {len(failures)}')
    return int(bool(failures))


if __name__ == '__main__':
    raise SystemExit(main())
