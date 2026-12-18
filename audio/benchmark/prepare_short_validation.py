"""Build short real-speech sanity checks from annotated SUMM-RE recordings."""
import argparse
import json
from pathlib import Path
import wave


# These non-tuning meetings contain contiguous intervals with only one or two
# speakers according to the human annotation. Audio is cropped, not synthesized.
CLIPS = [('033c_EBPH', 0, 30, 1), ('021b_EADD', 5, 35, 1),
         ('027a_EBRH', 25, 55, 2), ('018a_EARZ', 20, 50, 2)]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('dataset', type=Path)
    p.add_argument('output', type=Path)
    args = p.parse_args()
    for meeting, start, end, expected in CLIPS:
        source = args.dataset / meeting
        ref = json.loads((source / 'reference.json').read_text(encoding='utf-8'))
        clip = args.output / f'{meeting}_{start:03d}_{end:03d}'
        clip.mkdir(parents=True, exist_ok=True)
        turns = []
        for turn in ref['speaker_turns']:
            a, b = max(start, turn['start']), min(end, turn['end'])
            if b > a:
                turns.append(dict(turn, start=a-start, end=b-start))
        assert len({r['speaker'] for r in turns}) == expected
        words = [dict(w, start=max(start, w['start'])-start, end=min(end, w['end'])-start)
                 for w in ref['words'] if min(end, w['end']) > max(start, w['start'])]
        with wave.open(str(source/'audio.wav'), 'rb') as src:
            rate = src.getframerate()
            src.setpos(int(start * rate))
            data = src.readframes(int((end-start)*rate))
            with wave.open(str(clip/'audio.wav'), 'wb') as dst:
                dst.setparams(src.getparams())
                dst.writeframes(data)
        ref.update(start=0, end=end-start, speaker_turns=turns, words=words,
                   speakers=sorted({r['speaker'] for r in turns}), clip_source=meeting,
                   clip_source_interval=[start, end])
        (clip/'reference.json').write_text(json.dumps(ref, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'{clip.name}: {expected} annotated speakers')


if __name__ == '__main__':
    main()
