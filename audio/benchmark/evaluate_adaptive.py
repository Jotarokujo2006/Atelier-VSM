"""Evaluate the predeclared low-overlap speaker clustering routing rule."""
import argparse
import csv
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from diarization import BASELINE_PROFILE, adaptive_profile, accept_adaptive_candidate
from evaluate_diarization import evaluate


def prediction(folder, profile):
    t, fa, fb, ratio = profile
    suffix = '' if ratio == .2 else f'_ratio_{ratio:.3f}'
    return json.loads((folder/f'threshold_{t:.3f}_fa_{fa:.3f}_fb_{fb:.3f}{suffix}.json').read_text())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('dataset', type=Path)
    p.add_argument('sweep', type=Path, help='Sweep with baseline and both adaptive profiles')
    p.add_argument('--short-sweep', type=Path, help='Optional second sweep for short-turn profiles')
    p.add_argument('--output-dir', type=Path, required=True)
    p.add_argument('--unguarded', action='store_true', help='Reproduce the original experimental adaptive rule')
    args = p.parse_args()
    settings = json.loads((args.sweep/'settings.json').read_text())
    args.output_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for meeting in settings['meetings']:
        ref = json.loads((args.dataset/meeting/'reference.json').read_text())
        baseline = prediction(args.sweep/meeting, BASELINE_PROFILE)
        chosen = adaptive_profile(baseline['speaker_turns'])
        path = (args.short_sweep if chosen[3] < .2 and args.short_sweep else args.sweep)/meeting
        candidate = prediction(path, chosen)
        if not args.unguarded and not accept_adaptive_candidate(baseline['speaker_turns'], candidate['speaker_turns'], chosen):
            candidate, chosen = baseline, BASELINE_PROFILE
        expected = len({t['speaker'] for t in ref['speaker_turns']})
        for label, h, profile in [('baseline', baseline, BASELINE_PROFILE), ('adaptive', candidate, chosen)]:
            score = evaluate(ref['speaker_turns'], h['speaker_turns'], ref['start'], ref['end'])
            detected = len({t['speaker'] for t in h['speaker_turns']})
            error = sum(score[k] for k in ('missed_speaker_seconds', 'false_alarm_speaker_seconds', 'confused_speaker_seconds'))
            rows.append(dict(meeting=meeting, method=label, profile=','.join(map(str,profile)), expected=expected,
                             detected=detected, der_percent=score['der_percent'], error_seconds=error,
                             reference_seconds=score['reference_speaker_seconds']))
        folder = args.output_dir/meeting
        folder.mkdir(exist_ok=True)
        (folder/'audio.json').write_text(json.dumps(candidate, ensure_ascii=False, indent=2))
    with (args.output_dir/'results.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
    summary = []
    for label in ('baseline', 'adaptive'):
        batch = [r for r in rows if r['method']==label]
        summary.append(dict(method=label, recordings=len(batch), correct_speaker_counts=sum(r['expected']==r['detected'] for r in batch),
                            der_percent=100*sum(r['error_seconds'] for r in batch)/sum(r['reference_seconds'] for r in batch)))
    with (args.output_dir/'summary.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(summary[0])); writer.writeheader(); writer.writerows(summary)
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
