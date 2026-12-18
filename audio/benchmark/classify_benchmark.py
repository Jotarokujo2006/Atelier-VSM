"""Describe recording difficulty from reference annotations, not predictions."""
import argparse
import csv
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from diarization import build_timeline


def classify(reference):
    start, end = reference['start'], reference['end']
    turns = [dict(speaker=t['speaker'], start=max(start, t['start']), end=min(end, t['end']))
             for t in reference['speaker_turns'] if t['end'] > start and t['start'] < end]
    spans = build_timeline(turns)
    speech = sum(s['end'] - s['start'] for s in spans)
    overlap = sum(s['end'] - s['start'] for s in spans if len(s['speakers']) > 1)
    speakers = len({t['speaker'] for t in turns})
    # Count transitions between consecutive single-speaker spans, ignoring
    # overlap spans rather than inventing a dominant voice during overlap.
    solo = [s['speakers'][0] for s in spans if len(s['speakers']) == 1]
    changes = sum(a != b for a, b in zip(solo, solo[1:]))
    overlap_pct = 100 * overlap / speech if speech else 0
    change_rate = changes * 60 / speech if speech else 0
    if not speech:
        difficulty = 'no_speech'
    elif overlap_pct >= 15 or change_rate >= 20 or speakers >= 5:
        difficulty = 'hard'
    elif overlap_pct >= 5 or change_rate >= 10 or speakers >= 3:
        difficulty = 'medium'
    else:
        difficulty = 'easy'
    return dict(difficulty=difficulty, speakers=speakers, duration_seconds=round(end-start, 2),
                speech_seconds=round(speech, 2), overlap_percent=round(overlap_pct, 2),
                speaker_changes_per_speech_minute=round(change_rate, 2))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('dataset', type=Path)
    args = p.parse_args()
    rows = []
    for path in sorted(args.dataset.rglob('reference.json')):
        ref = json.loads(path.read_text(encoding='utf-8'))
        rows.append(dict(meeting=str(path.parent.relative_to(args.dataset)), **classify(ref)))
    if not rows:
        p.error('No reference.json files found')
    target = args.dataset / 'difficulty.csv'
    with target.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    for row in rows:
        print(f"{row['meeting']}: {row['difficulty']} | {row['speakers']} speakers | {row['overlap_percent']}% overlap | {row['speaker_changes_per_speech_minute']} changes/min")
    print(f'Index: {target}')


if __name__ == '__main__':
    main()
