"""Compare speaker turns to a manually annotated reference; labels may differ."""

import argparse
import json
from pathlib import Path


def evaluate(reference, hypothesis, start, end):
    """Exact interval integration, global optimal label mapping, no forgiveness collar."""
    import numpy as np
    from scipy.optimize import linear_sum_assignment
    # An unknown prediction must count as missed identification, not be mapped
    # optimally onto a real speaker as if UNKNOWN were a known voice.
    hypothesis = [row for row in hypothesis if row.get("speaker") is not None]

    if end <= start:
        raise ValueError("Reference evaluation interval must have positive duration")
    for rows in (reference, hypothesis):
        if any(r["end"] <= r["start"] for r in rows):
            raise ValueError("Speaker turns must have positive duration")
    ref_labels = sorted({r["speaker"] for r in reference})
    hyp_labels = sorted({r["speaker"] for r in hypothesis})
    points = sorted({start, end} | {
        max(start, min(end, r[k])) for rows in (reference, hypothesis)
        for r in rows for k in ("start", "end")})
    spans = []
    agreement = np.zeros((len(ref_labels), len(hyp_labels)))
    for a, b in zip(points, points[1:]):
        mid = (a + b) / 2
        ref = {r["speaker"] for r in reference if r["start"] <= mid < r["end"]}
        hyp = {r["speaker"] for r in hypothesis if r["start"] <= mid < r["end"]}
        spans.append((b - a, ref, hyp))
        for i, rl in enumerate(ref_labels):
            for j, hl in enumerate(hyp_labels):
                if rl in ref and hl in hyp:
                    agreement[i, j] += b - a
    rows, cols = linear_sum_assignment(-agreement)
    mapping = {hyp_labels[j]: ref_labels[i] for i, j in zip(rows, cols)}
    missed = false_alarm = confusion = reference_time = 0.0
    for duration, ref, hyp in spans:
        correct = len(ref & {mapping.get(s) for s in hyp})
        reference_time += duration * len(ref)
        missed += duration * max(0, len(ref) - len(hyp))
        false_alarm += duration * max(0, len(hyp) - len(ref))
        confusion += duration * (min(len(ref), len(hyp)) - correct)
    if reference_time == 0:
        raise ValueError("Reference has no speech within the evaluation interval")
    return {"der_percent": 100 * (missed + false_alarm + confusion) / reference_time,
            "missed_speaker_seconds": missed, "false_alarm_speaker_seconds": false_alarm,
            "confused_speaker_seconds": confusion, "reference_speaker_seconds": reference_time,
            "hypothesis_to_reference_labels": mapping,
            "note": "Lower DER is better. Overlap is included, no collar; rough manual boundaries affect this score."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="JSON with start, end, speaker_turns")
    parser.add_argument("hypothesis", type=Path)
    parser.add_argument("--timeline", choices=["regular", "exclusive"], default="regular")
    args = parser.parse_args()
    ref = json.loads(args.reference.read_text(encoding="utf-8"))
    hyp = json.loads(args.hypothesis.read_text(encoding="utf-8"))
    key = {"regular": "speaker_turns", "exclusive": "exclusive_turns"}[args.timeline]
    if key not in hyp:
        parser.error(f"Hypothesis has no {key}")
    print(json.dumps(evaluate(ref["speaker_turns"], hyp[key], ref["start"], ref["end"]), indent=2))


if __name__ == "__main__":
    main()
