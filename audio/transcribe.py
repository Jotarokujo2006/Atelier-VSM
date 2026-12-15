#!/usr/bin/env python3
"""Audio to speaker-labeled text, with overlap flags, caching and timings."""
import argparse
from bisect import bisect_left, bisect_right
from itertools import accumulate
from collections import defaultdict
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import unicodedata
import re

from gpu_runtime import VERBATIM_FR, configure, whisper_device, recognize, recognize_regions
from measurement_review import review_measurements
from speech_recovery import recover_missing_speech, uncovered_speech

configure()

from diarization import build_timeline, decode_audio, diarize_audio, validate_profile


@contextmanager
def measure(timings, name):
    start = time.perf_counter()
    print(f"Starting {name}…", file=sys.stderr)
    try:
        yield
    finally:
        timings[name] = time.perf_counter() - start
        print(f"{name}: {timings[name]:.2f}s", file=sys.stderr)


def lexical_words(words):
    """Keep split names/contractions and punctuation together before attribution."""
    merged = []
    for word in words:
        text = word["text"]
        punctuation = bool(text.strip()) and all(unicodedata.category(c).startswith("P") for c in text.strip())
        continuation = bool(text) and not text[0].isspace()
        if merged and word["start"] - merged[-1]["end"] <= 0.15 and (punctuation or continuation):
            merged[-1]["text"] += text
            merged[-1]["end"] = max(merged[-1]["end"], word["end"])
            if word.get("probability") is not None:
                previous = merged[-1].get("probability")
                merged[-1]["probability"] = word["probability"] if previous is None else min(previous, word["probability"])
        else:
            merged.append(dict(word))
    return merged


class TurnIndex:
    """Find candidate intervals even for nested turns and unordered words."""
    def __init__(self, turns):
        self.rows = sorted(turns, key=lambda t: t["start"])
        self.starts = [t["start"] for t in self.rows]
        self.ends = list(accumulate((t["end"] for t in self.rows), max))

    def between(self, start, end):
        return self.rows[bisect_left(self.ends, start):bisect_right(self.starts, end)]


def label_words(result, max_speaker_gap=0.1):
    turns = result.get("exclusive_turns") or result["speaker_turns"]
    regular_labels = {t["speaker"] for t in result["speaker_turns"]}
    exclusive_labels = {t["speaker"] for t in turns}
    result["quality_warnings"] = list(result.get('quality_warnings') or [])
    if len(regular_labels) > 1 and len(exclusive_labels) == 1:
        warning = ("DIARIZATION FAILED QUALITY CHECK: multiple speakers appear in regular turns, "
                   "but only one survives in the exclusive timeline. Speaker labels are unreliable; "
                   "check the speaker count and listen to the recording.")
        result["quality_warnings"].append(warning)
        print(warning, file=sys.stderr)
    overlaps = [s for s in build_timeline(result["speaker_turns"]) if len(s["speakers"]) > 1]
    index = TurnIndex(turns)
    overlap_index = TurnIndex(overlaps)
    groups = []
    located_words = []
    nearby_words = 0
    for segment in result["segments"]:
        if "words" not in segment:
            raise ValueError("Word timestamps missing: rerun without --reuse-results")
        for word in lexical_words(segment["words"]):
            scores = defaultdict(float)
            nearby_turns = index.between(word["start"], max(word["start"], word["end"]))
            for turn in nearby_turns:
                if turn["speaker"] is None:
                    continue
                duration = min(word["end"], turn["end"]) - max(word["start"], turn["start"])
                # Whisper occasionally emits a zero-duration word. Use its point
                # timestamp rather than dropping it or producing a false unknown.
                if word["end"] <= word["start"] and turn["start"] <= word["start"] < turn["end"]:
                    duration = 1.0
                if duration > 0:
                    scores[turn["speaker"]] += duration
            ranked = sorted(scores, key=lambda s: (-scores[s], s))
            speaker = ranked[0] if ranked else None
            if len(ranked) > 1 and abs(scores[ranked[0]] - scores[ranked[1]]) < 1e-6:
                speaker = None
            if speaker is not None and word["end"] > word["start"]:
                # A tiny known tail must not label a word whose duration is
                # mostly unknown or outside the detected speech timeline.
                if scores[speaker] < 0.5 * (word["end"] - word["start"]):
                    speaker = None
            inferred_nearby = False
            if speaker is None and max_speaker_gap > 0:
                # Word alignment and speech boundaries can differ slightly.
                # A uniquely nearby speaker is useful but remains uncertain.
                midpoint = (word["start"] + word["end"]) / 2
                distances = {}
                # Include competitors inside the 50 ms ambiguity margin.
                radius = max_speaker_gap + 0.050001
                for turn in index.between(midpoint - radius, midpoint + radius):
                    label = turn["speaker"]
                    if label is not None:
                        gap = max(turn["start"] - midpoint, midpoint - turn["end"], 0.0)
                        distances[label] = min(distances.get(label, float("inf")), gap)
                nearby = sorted(distances, key=distances.get)
                if nearby and distances[nearby[0]] <= max_speaker_gap and (len(nearby) == 1 or distances[nearby[1]] - distances[nearby[0]] > 0.05):
                    speaker = nearby[0]
                    inferred_nearby = True
                    nearby_words += 1
            overlap = any(min(word["end"], s["end"]) > max(word["start"], s["start"])
                          or (word["end"] <= word["start"] and s["start"] <= word["start"] < s["end"])
                          for s in overlap_index.between(word["start"], max(word["start"], word["end"])))
            uncertain = speaker is None or inferred_nearby or overlap or len(ranked) > 1 or word.get("alignment_status") in {"failed", "unsupported", "conflict"} or any(
                t.get("uncertain", False) and min(word["end"], t["end"]) > max(word["start"], t["start"])
                for t in nearby_turns)
            key = (speaker, overlap, uncertain)
            probability = word.get("probability")
            if (groups and (groups[-1]["speaker"], groups[-1]["overlap"], groups[-1]["uncertain"]) == key
                    and 0 <= word["start"] - groups[-1]["end"] <= 0.8):
                groups[-1]["text"] += word["text"]
                groups[-1]["end"] = word["end"]
                if probability is not None:
                    previous = groups[-1]["min_word_probability"]
                    groups[-1]["min_word_probability"] = probability if previous is None else min(previous, probability)
            else:
                groups.append({"start": word["start"], "end": word["end"], "speaker": speaker,
                               "text": word["text"], "overlap": overlap, "uncertain": uncertain,
                               "min_word_probability": probability})
            located_words.append((word, len(groups) - 1))
    for group in groups:
        group["text"] = group["text"].strip()
        probability = group["min_word_probability"]
        group["review_required"] = group["uncertain"] or (probability is not None and probability < 0.65)
        # Flag quantities for the downstream team without changing the source text.
        group["contains_quantity"] = bool(re.search(r"\d|\b(?:zéro|un|une|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|onze|douze|treize|quatorze|quinze|seize|vingt|trente|quarante|cinquante|soixante|cent|cents|mille|million)\b", group["text"], re.IGNORECASE))
    measurements = review_measurements(located_words)
    for item in measurements:
        indices = item["group_indices"]
        speakers = {groups[i]["speaker"] for i in indices}
        item["speaker"] = next(iter(speakers)) if len(speakers) == 1 else None
        item["review_required"] = (item["correction_nearby"] or item["speaker"] is None
                                   or any(groups[i]["review_required"] for i in indices))
        for i in indices:
            groups[i]["contains_quantity"] = True
            if item["review_required"]:
                groups[i]["review_required"] = True
    result["measurement_candidates"] = measurements
    result.update(schema_version=4, speaker_segments=groups, overlaps=overlaps)
    result["review_summary"] = {
        "measurement_count": len(measurements),
        "speaker_count": len(regular_labels),
        "nearby_attributed_words": nearby_words,
        "unknown_speaker_segments": sum(g["speaker"] is None for g in groups),
        "max_speaker_gap_seconds": max_speaker_gap,
        "segments_to_review": sum(g["review_required"] for g in groups),
        "quantity_segments_to_review": sum(g["review_required"] and g["contains_quantity"] for g in groups),
        "note": "Confidence threshold is heuristic, not a calibrated accuracy estimate; quantities should be checked against audio.",
    }
    result["overlap_text_warning"] = "Speaker attribution is estimated. Overlapping words may be missing; no source separation is performed."
    return result


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path)
    parser.add_argument("--model", default="large-v3", help="large-v3 for quality; medium or small for faster CPU inference")
    parser.add_argument("--model-dir", type=Path, default=None, help="Optional Whisper download/cache directory (e.g. external SSD)")
    parser.add_argument("--whisper-device", choices=["auto", "cpu", "cuda"], default="auto")
    parser.add_argument("--language", default="fr")
    parser.add_argument("--num-speakers", type=int)
    parser.add_argument("--whisper-only", action="store_true", help="Skip speaker detection, CTC and gap recovery")
    parser.add_argument("--diarization-profile", nargs=3, type=float, metavar=("THRESHOLD", "FA", "FB"), help="Optional VBx clustering parameters")
    parser.add_argument("--min-active-ratio", type=float, help="Optional minimum clean speech ratio for clustering")
    parser.add_argument("--adaptive-diarization", action=argparse.BooleanOptionalAction, default=True, help="Choose clustering profile from predicted turn-taking conditions (default)")
    parser.add_argument("--diarization-model-path", type=Path, help="Optional local Community-1 model directory")
    parser.add_argument("--speaker-gap", type=float, default=0.1, help="Maximum time gap for uncertain nearest-speaker attribution (0 disables)")
    parser.add_argument("--beam-size", type=int, default=5, help="5 for quality; 1 for speed")
    parser.add_argument("--verbatim-fr", action="store_true", help="Use a French style prompt to preserve hesitations and repetitions")
    parser.add_argument("--no-vad", action="store_true", help="Transcribe without filtering speech intervals")
    parser.add_argument('--repair-gaps', action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--align-words", action=argparse.BooleanOptionalAction, default=True, help="Re-estimate French word timestamps with a CTC acoustic model")
    parser.add_argument("--alignment-device", choices=["auto", "cpu", "cuda"], default="auto")
    parser.add_argument("--threads", type=int, default=min(8, max(1, (os.cpu_count() or 2) // 2)))
    parser.add_argument("--diarization-device", choices=["auto", "cpu", "cuda"], default="auto")
    parser.add_argument("--output-dir", type=Path, default=Path("outputs_labeled"))
    parser.add_argument("--cache-dir", type=Path, default=Path(".audio_cache"))
    parser.add_argument("--reuse-results", type=Path, help="Saved JSON with words and speaker_turns")
    parser.add_argument("--reuse-speakers", type=Path, help="Reuse speaker turns while recalculating transcription")
    parser.add_argument("--relabel-with", type=Path, help="Replace speaker turns in --reuse-results with a new diarization JSON")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    args.whisper_device = whisper_device(args.whisper_device)
    try:
        validate_profile(args.diarization_profile, args.min_active_ratio)
    except ValueError as exc:
        parser.error(str(exc))
    if (args.diarization_profile is not None or args.min_active_ratio is not None) and (args.reuse_results or args.reuse_speakers):
        parser.error("Clustering parameters require new diarization, not reused speaker turns")
    if not 0 <= args.speaker_gap <= 1:
        parser.error("--speaker-gap must be between zero and one second")
    audio = args.audio.expanduser().resolve()
    if not audio.is_file():
        parser.error(f"Audio not found: {audio}")
    if args.verbatim_fr and (args.language != "fr" or args.reuse_results):
        parser.error("--verbatim-fr requires new French transcription")
    if args.whisper_only:
        if args.reuse_results or args.reuse_speakers or args.num_speakers:
            parser.error("--whisper-only cannot use speaker or saved result options")
        args.align_words = args.repair_gaps = False
    if args.reuse_results and args.reuse_speakers:
        parser.error("Choose --reuse-results or --reuse-speakers")
    if args.relabel_with and not args.reuse_results:
        parser.error("--relabel-with requires --reuse-results")
    if min(args.threads, args.beam_size, args.num_speakers or 1) < 1 or args.num_speakers == 0:
        parser.error("Thread, beam and speaker counts must be positive")
    output_dir = args.output_dir.expanduser().resolve()
    outputs = [output_dir / (audio.stem + ext) for ext in (".txt", ".json")]
    if audio in outputs or (args.reuse_results and args.reuse_results.resolve() in outputs):
        parser.error("Choose another output directory to protect the source")
    if args.reuse_speakers and args.reuse_speakers.resolve() in outputs:
        parser.error("Choose another output directory to protect the speaker source")
    if args.relabel_with and args.relabel_with.resolve() in outputs:
        parser.error("Choose another output directory to protect the diarization source")
    if not args.overwrite and any(p.exists() for p in outputs):
        parser.error("Output exists. Use another --output-dir or --overwrite")
    timings = {}
    total_start = time.perf_counter()
    try:
        with measure(timings, "audio_hash"):
            with audio.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()

        def validate_source(saved):
            if saved.get("source_file") != audio.name or "speaker_turns" not in saved:
                raise ValueError("Saved result must refer to this audio and contain speaker turns")
            if saved.get("source_sha256") and saved["source_sha256"] != digest:
                raise ValueError("Saved result belongs to different audio content")

        if args.reuse_results:
            with measure(timings, "reuse_saved_results"):
                result = json.loads(args.reuse_results.read_text(encoding="utf-8"))
                validate_source(result)
            for key in ('refined_turns', 'speaker_refinement', 'speaker_refinement_device'):
                result.pop(key, None)
            if args.relabel_with:
                diar = json.loads(args.relabel_with.read_text(encoding="utf-8"))
                validate_source(diar)
                for key in ("speaker_turns", "exclusive_turns", "diarization_model", "diarization_device", "diarization_profile", "diarization_mode", "diarization_routing"):
                    result.pop(key, None)
                    if key in diar:
                        result[key] = diar[key]
                if "threshold" in diar:
                    result["diarization_profile"] = {"threshold": diar["threshold"], "fa": diar.get("fa", 0.07), "fb": diar.get("fb", 0.80), "min_active_ratio": diar.get("min_active_ratio", 0.20)}
        else:
            def cached_path(task, options):
                key = hashlib.sha256(json.dumps([3, digest, task, options], sort_keys=True).encode()).hexdigest()
                return args.cache_dir / (key + ".json")
            # Separate the upgraded cache from older outputs without confidence scores.
            asr_options = [args.model, args.language, args.beam_size, "word_probability_v1"]
            if args.whisper_device != "cpu":
                asr_options.extend([args.whisper_device, "int8_float16"])
            if args.verbatim_fr:
                asr_options.extend(["verbatim_fr", VERBATIM_FR])
            if args.no_vad:
                asr_options.append("no_vad")
            asr_path = cached_path("transcription", asr_options)
            diar_options = ["community-1-fp32-v3", args.num_speakers, args.diarization_device]
            if args.diarization_profile is not None:
                diar_options.extend(args.diarization_profile)
            if args.min_active_ratio is not None:
                diar_options.extend(["min_active_ratio", args.min_active_ratio])
            if args.adaptive_diarization and args.num_speakers is None and args.diarization_profile is None and args.min_active_ratio is None:
                diar_options.append("adaptive_v2")
            if args.diarization_model_path is not None:
                diar_options.extend(["local_model", str(args.diarization_model_path.resolve())])
            diar_path = cached_path("diarization", diar_options)
            samples = None
            if asr_path.exists():
                print("Reusing cached transcription.", file=sys.stderr)
                result = json.loads(asr_path.read_text(encoding="utf-8"))
            else:
                with measure(timings, "audio_decode"):
                    samples = decode_audio(audio)
                with measure(timings, "whisper_imports"):
                    from faster_whisper import WhisperModel
                rows, info = recognize(samples, args, timings, measure)
                result = {"source_file": audio.name, "language": info.language,
                          "model": args.model, "whisper_device": args.whisper_device, "beam_size": args.beam_size, "vad_filter": not args.no_vad,
                          "duration_seconds": info.duration, "segments": rows,
                          "text": " ".join(s["text"] for s in rows)}
                if args.verbatim_fr:
                    result["transcription_style"] = "verbatim_fr"
                save_json(asr_path, result)
            if args.whisper_only:
                diar = {"speaker_turns": [], "diarization_mode": "disabled"}
                result.setdefault("quality_warnings", []).append(
                    "Mode Whisper seul. Les intervenants et les chevauchements ne sont pas identifiés.")
            elif args.reuse_speakers:
                with measure(timings, "reuse_saved_speakers"):
                    diar = json.loads(args.reuse_speakers.read_text(encoding="utf-8"))
                    validate_source(diar)
            elif diar_path.exists():
                print("Reusing cached speaker turns.", file=sys.stderr)
                diar = json.loads(diar_path.read_text(encoding="utf-8"))
            else:
                if samples is None:
                    with measure(timings, "audio_decode"):
                        samples = decode_audio(audio)
                with measure(timings, "diarization_total"):
                    diar = diarize_audio(audio, num_speakers=args.num_speakers, samples=samples,
                                         timings=timings, device=args.diarization_device, profile=args.diarization_profile, min_active_ratio=args.min_active_ratio, adaptive=args.adaptive_diarization, model_path=args.diarization_model_path)
                save_json(diar_path, diar)
            if args.reuse_speakers:
                diar_options.append(hashlib.sha256(json.dumps(
                    diar.get("exclusive_turns") or diar["speaker_turns"], sort_keys=True
                ).encode()).hexdigest())
            for key in ("speaker_turns", "exclusive_turns", "diarization_model", "diarization_device", "diarization_profile", "diarization_mode", "diarization_routing"):
                if key in diar:
                    result[key] = diar[key]
            result["source_file"] = audio.name
        if not args.repair_gaps and not args.whisper_only and not args.reuse_results:
            turns = result.get("exclusive_turns") or result.get("speaker_turns", [])
            for start, end in uncovered_speech(result["segments"], turns):
                result.setdefault("quality_warnings", []).append(
                    f"Passage sans transcription de {start:.1f} à {end:.1f} s. Vérifier l’enregistrement.")
        if args.repair_gaps and not args.reuse_results:
            recovery_path = None if args.reuse_results else cached_path('speech_recovery', asr_options + diar_options + ['coverage-v4'])
            if recovery_path and recovery_path.exists():
                repaired = json.loads(recovery_path.read_text(encoding='utf-8'))
                result.update(repaired)
            else:
                turns = result.get('exclusive_turns') or result.get('speaker_turns', [])
                if uncovered_speech(result['segments'], turns):
                    if args.reuse_results or samples is None:
                        with measure(timings, 'recovery_audio_decode'):
                            samples = decode_audio(audio)
                    try:
                        result = recover_missing_speech(result, samples,
                            lambda audio_samples, gaps: recognize_regions(audio_samples, args, gaps, timings, measure))
                    except (OSError, RuntimeError) as exc:
                        result['speech_recovery'] = {'version': 1, 'error': str(exc)}
                        result.setdefault('quality_warnings', []).append('Récupération des passages manquants impossible ; transcription à vérifier.')
                else:
                    result = recover_missing_speech(result, None, lambda *_: [])
                if recovery_path and 'error' not in result['speech_recovery']:
                    save_json(recovery_path, {key: result[key] for key in ('segments', 'text', 'speech_recovery', 'quality_warnings')})
        if args.align_words and result.get("language") == "fr" and args.reuse_results is None:
            alignment_options = asr_options + ['french_ctc_v1']
            if args.repair_gaps:
                alignment_options += ['coverage-v4', diar_options, result.get('speech_recovery', {})]
            align_path = cached_path("word_alignment", alignment_options)
            if align_path.exists():
                aligned = json.loads(align_path.read_text(encoding="utf-8"))
                result.update(segments=aligned["segments"], word_alignment=aligned["word_alignment"])
            else:
                from word_alignment import force_align_words
                with measure(timings, "forced_word_alignment"):
                    result = force_align_words(audio, result, device=args.alignment_device, samples=samples)
                save_json(align_path, {"segments": result["segments"], "word_alignment": result["word_alignment"]})
        elif args.align_words and result.get("language") == "fr":
            from word_alignment import force_align_words
            with measure(timings, "forced_word_alignment"):
                result = force_align_words(audio, result, device=args.alignment_device)
        with measure(timings, "speaker_word_alignment"):
            result = label_words(result, max_speaker_gap=args.speaker_gap)
        result["source_sha256"] = digest
        result.pop('overlap_candidates', None)
        result.pop('overlap_recovery', None)
        lines = []
        for row in result["speaker_segments"]:
            speaker = row["speaker"]
            label = "Speaker " + str(int(speaker.rsplit("_", 1)[-1])) if speaker else "Speaker unknown"
            flag = " [overlap; attribution uncertain]" if row["overlap"] else (" [uncertain]" if row["uncertain"] else "")
            if row["review_required"] and not row["uncertain"]:
                flag += " [review required]"
            lines.append(f"[{row['start']:.2f}–{row['end']:.2f}] {label}{flag}: {row['text']}")
        timings["total_before_export"] = time.perf_counter() - total_start
        result["timings_seconds"] = {k: round(v, 3) for k, v in timings.items()}
        output_dir.mkdir(parents=True, exist_ok=True)
        outputs[0].write_text("\n".join(lines) + "\n", encoding="utf-8")
        save_json(outputs[1], result)
        print("\n".join(lines))
        print("\nTimings (seconds; totals include their substeps):")
        for name, duration in result["timings_seconds"].items():
            print(f"  {name}: {duration:.3f}")
        print(f"Text: {outputs[0]}\nJSON: {outputs[1]}")
        return 0
    except Exception as exc:
        print(f"Processing failed: {exc}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
