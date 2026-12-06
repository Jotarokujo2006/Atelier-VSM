"""Score alternative speaker timelines using identical saved ASR words."""
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from transcribe import label_words
from run_benchmark import speaker_word_errors


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('dataset', type=Path)
    p.add_argument('sweep', type=Path, help='Directory created by tune_diarization.py')
    p.add_argument('--asr-dir', type=Path, required=True, help='Saved benchmark outputs, with <meeting>/<version>/audio.json')
    p.add_argument('--asr-version', default='baseline')
    p.add_argument('--output-dir', type=Path, required=True)
    p.add_argument('--profile', nargs=4, type=float, metavar=('THRESHOLD', 'FA', 'FB', 'RATIO'))
    args = p.parse_args()
    settings = json.loads((args.sweep/'settings.json').read_text())
    profiles = [tuple(x) if len(x) == 4 else tuple(x)+(0.2,) for x in settings['profiles']]
    if args.profile is not None:
        profiles = list(dict.fromkeys([(0.6, 0.07, 0.8, 0.2), tuple(args.profile)]))
    out = args.output_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for meeting in settings['meetings']:
        ref = json.loads((args.dataset/meeting/'reference.json').read_text())
        asr = json.loads((args.asr_dir/meeting/args.asr_version/'audio.json').read_text())
        for threshold, fa, fb, ratio in profiles:
            suffix = '' if ratio == .2 else f'_ratio_{ratio:.3f}'
            diar = json.loads((args.sweep/meeting/f'threshold_{threshold:.3f}_fa_{fa:.3f}_fb_{fb:.3f}{suffix}.json').read_text())
            result = dict(asr, speaker_turns=diar['speaker_turns'], exclusive_turns=diar['exclusive_turns'])
            result = label_words(result, max_speaker_gap=0.1)
            errors, words = speaker_word_errors(ref, result)
            rows.append(dict(meeting=meeting, threshold=threshold, fa=fa, fb=fb, min_active_ratio=ratio,
                             asr_model=asr.get('model'), word_errors=errors, reference_words=words,
                             cpwer_percent=100*errors/words if words else None))
    sums = defaultdict(lambda: [0, 0, 0])
    for r in rows:
        key = tuple(r[k] for k in ('threshold', 'fa', 'fb', 'min_active_ratio'))
        sums[key][0] += r['word_errors']; sums[key][1] += r['reference_words']; sums[key][2] += 1
    summary = [dict(threshold=k[0], fa=k[1], fb=k[2], min_active_ratio=k[3], recordings=v[2], cpwer_percent=100*v[0]/v[1]) for k,v in sums.items() if v[1]]
    for filename, records in [('results.csv', rows), ('summary.csv', summary)]:
        if records:
            with (out/filename).open('w', newline='', encoding='utf-8') as stream:
                writer = csv.DictWriter(stream, fieldnames=list(records[0])); writer.writeheader(); writer.writerows(records)
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
