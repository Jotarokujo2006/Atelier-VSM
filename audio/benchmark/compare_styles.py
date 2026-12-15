"""Compare French decoding modes on SUMM-RE folders, without diarization."""
import argparse
import csv
import json
from pathlib import Path
import sys

from run_benchmark import tokenize, distance
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gpu_runtime import VERBATIM_FR


def scores(ref, text):
    reference = tokenize(" ".join(w["text"] for w in sorted(ref["words"], key=lambda w: (w["start"], w["end"]))))
    hypothesis = tokenize(text)

    def clean(tokens):
        return [w for w in tokens if w not in ("euh", "heu")]

    return [distance(reference, hypothesis), len(reference),
            distance(clean(reference), clean(hypothesis)), len(clean(reference))]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dataset", type=Path)
    p.add_argument("--model", default="medium", help="Model name or local CTranslate2 folder")
    args = p.parse_args()
    refs = sorted(args.dataset.glob("*/reference.json"))
    if not refs:
        p.error("No reference.json files under dataset/*")
    from faster_whisper import WhisperModel
    model = WhisperModel(args.model, device="cpu", compute_type="int8", cpu_threads=4)
    output = csv.writer(sys.stdout)
    output.writerow(["mode", "clip", "errors", "words", "errors_without_euh", "words_without_euh"])
    for name, options in [("baseline", {}), ("verbatim", {"initial_prompt": VERBATIM_FR}),
                          ("fast", {"beam_size": 1})]:
        totals = [0] * 4
        for path in refs:
            ref = json.loads(path.read_text(encoding="utf-8"))
            segments, _ = model.transcribe(str(path.with_name("audio.wav")), language="fr",
                                            vad_filter=True, word_timestamps=True, **options)
            row = scores(ref, " ".join(s.text.strip() for s in segments))
            output.writerow([name, path.parent.name, *row])
            totals = [x + y for x, y in zip(totals, row)]
        output.writerow([name, "TOTAL", *totals])


if __name__ == "__main__":
    main()
