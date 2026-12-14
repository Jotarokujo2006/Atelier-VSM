#!/usr/bin/env python3
"""Audio to speaker-labeled text, with overlap flags, caching and timings."""
import argparse
from collections import defaultdict
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import unicodedata

from diarization import build_timeline, decode_audio, diarize_audio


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
        else:
            merged.append(dict(word))
    return merged


def label_words(result):
    turns = result.get("exclusive_turns") or result["speaker_turns"]
    regular_labels = {t["speaker"] for t in result["speaker_turns"]}
    exclusive_labels = {t["speaker"] for t in turns}
    result["quality_warnings"] = []
    if len(regular_labels) > 1 and len(exclusive_labels) == 1:
        warning = ("DIARIZATION FAILED QUALITY CHECK: multiple speakers appear in regular turns, "
                   "but only one survives in the exclusive timeline. Speaker labels are unreliable; "
                   "check the speaker count and listen to the recording.")
        result["quality_warnings"].append(warning)
        print(warning, file=sys.stderr)
    overlaps = [s for s in build_timeline(result["speaker_turns"]) if len(s["speakers"]) > 1]
    groups = []
    for segment in result["segments"]:
        if "words" not in segment:
            raise ValueError("Word timestamps missing: rerun without --reuse-results")
        for word in lexical_words(segment["words"]):
            scores = defaultdict(float)
            for turn in turns:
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
            overlap = any(min(word["end"], s["end"]) > max(word["start"], s["start"])
                          or (word["end"] <= word["start"] and s["start"] <= word["start"] < s["end"])
                          for s in overlaps)
            uncertain = speaker is None or overlap or len(ranked) > 1 or word.get("alignment_status") in {"failed", "unsupported", "conflict"} or any(
                t.get("uncertain", False) and min(word["end"], t["end"]) > max(word["start"], t["start"])
                for t in turns)
            key = (speaker, overlap, uncertain)
            if (groups and (groups[-1]["speaker"], groups[-1]["overlap"], groups[-1]["uncertain"]) == key
                    and 0 <= word["start"] - groups[-1]["end"] <= 0.8):
                groups[-1]["text"] += word["text"]
                groups[-1]["end"] = word["end"]
            else:
                groups.append({"start": word["start"], "end": word["end"], "speaker": speaker,
                               "text": word["text"], "overlap": overlap, "uncertain": uncertain})
    for group in groups:
        group["text"] = group["text"].strip()
    result.update(schema_version=4, speaker_segments=groups, overlaps=overlaps)
    result["overlap_text_warning"] = "Speaker attribution is estimated. Overlapping words may be missing; no source separation is performed."
    return result


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


# Whisper imite l'orthographe ET la ponctuation du contexte initial : des phrases courtes, ponctuées comme le guide
# de dictée, font mieux reconnaître les termes VSM (« soudage » plutôt que « Sao-Dj ») sans fondre les phrases.
VOCABULAIRE_VSM = ("Fournisseur : magasin. Client : expédition. Pilotage : atelier. "
                   "Étapes : découpe, sciage, pliage, soudure, soudage, ébavurage, usinage, injection, assemblage, "
                   "montage, peinture, contrôle final, emballage. Demande client : 80 pièces par jour. "
                   "Temps net disponible : 420 minutes par jour. Soudage : cycle 90 secondes. "
                   "Stock avant assemblage : 150 pièces. Attente avant contrôle : 45 minutes.")


def whisper_prompt(extra):
    extra = (extra or "").strip()
    if extra.lower() == "aucun":
        return ""
    return VOCABULAIRE_VSM + (f" Vocabulaire de l'atelier : {extra}." if extra else "")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path)
    parser.add_argument("--model", default="small")
    parser.add_argument("--whisper-device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--language", default="fr")
    parser.add_argument("--num-speakers", type=int)
    parser.add_argument("--beam-size", type=int, default=1, help="1 for speed; 5 for quality comparison")
    parser.add_argument("--no-vad", action="store_true", help="Transcribe without filtering speech intervals")
    parser.add_argument("--align-words", action=argparse.BooleanOptionalAction, default=True, help="Re-estimate French word timestamps with a CTC acoustic model")
    parser.add_argument("--alignment-device", choices=["auto", "cpu", "cuda"], default="auto")
    parser.add_argument("--threads", type=int, default=min(4, os.cpu_count() or 1))
    parser.add_argument("--diarization-device", choices=["auto", "cpu", "cuda"], default="auto")
    parser.add_argument("--output-dir", type=Path, default=Path("outputs_labeled"))
    parser.add_argument("--cache-dir", type=Path, default=Path(".audio_cache"))
    parser.add_argument("--reuse-results", type=Path, help="Saved JSON with words and speaker_turns")
    parser.add_argument("--reuse-speakers", type=Path, help="Reuse speaker turns while recalculating transcription")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--vocabulary", default=os.environ.get("VSM_VOCABULAIRE", ""),
                        help="Mots propres à l'atelier, séparés par des virgules ; « aucun » désactive aussi la liste VSM par défaut")
    args = parser.parse_args(argv)
    audio = args.audio.expanduser().resolve()
    if not audio.is_file():
        parser.error(f"Audio not found: {audio}")
    if args.reuse_results and args.reuse_speakers:
        parser.error("Choose --reuse-results or --reuse-speakers")
    if min(args.threads, args.beam_size, args.num_speakers or 1) < 1 or args.num_speakers == 0:
        parser.error("Thread, beam and speaker counts must be positive")
    output_dir = args.output_dir.expanduser().resolve()
    outputs = [output_dir / (audio.stem + ext) for ext in (".txt", ".json")]
    if audio in outputs or (args.reuse_results and args.reuse_results.resolve() in outputs):
        parser.error("Choose another output directory to protect the source")
    if args.reuse_speakers and args.reuse_speakers.resolve() in outputs:
        parser.error("Choose another output directory to protect the speaker source")
    if not args.overwrite and any(p.exists() for p in outputs):
        parser.error("Output exists. Use another --output-dir or --overwrite")
    timings = {}
    total_start = time.perf_counter()
    try:
        if args.reuse_results:
            with measure(timings, "reuse_saved_results"):
                result = json.loads(args.reuse_results.read_text(encoding="utf-8"))
                if result.get("source_file") != audio.name or "speaker_turns" not in result:
                    raise ValueError("Saved result must refer to this audio and contain speaker turns")
            for key in ('refined_turns', 'speaker_refinement', 'speaker_refinement_device'):
                result.pop(key, None)
        else:
            with measure(timings, "audio_hash"):
                with audio.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
            def cached_path(task, options):
                key = hashlib.sha256(json.dumps([3, digest, task, options], sort_keys=True).encode()).hexdigest()
                return args.cache_dir / (key + ".json")
            # Preserve previous ASR keys unless VAD behavior actually changes.
            asr_options = [args.model, args.language, args.beam_size]
            prompt = whisper_prompt(args.vocabulary)
            if prompt:
                asr_options.append(prompt)
            if args.whisper_device != "cpu":
                asr_options.extend([args.whisper_device, "int8_float16"])
            if args.no_vad:
                asr_options.append("no_vad")
            asr_path = cached_path("transcription", asr_options)
            diar_options = ["community-1", args.num_speakers, args.diarization_device]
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
                with measure(timings, "whisper_model_loading"):
                    model = WhisperModel(args.model, device=args.whisper_device,
                                         compute_type="int8_float16" if args.whisper_device == "cuda" else "int8",
                                         cpu_threads=args.threads,
                                         download_root=str(Path(__file__).parent / "models"))
                with measure(timings, "transcription_inference"):
                    segments, info = model.transcribe(samples, task="transcribe",
                        language=None if args.language == "auto" else args.language,
                        beam_size=args.beam_size, word_timestamps=True, vad_filter=not args.no_vad,
                        initial_prompt=prompt or None)
                    rows = [{"start": float(s.start), "end": float(s.end), "text": s.text.strip(),
                             "words": [{"start": float(w.start), "end": float(w.end), "text": w.word}
                                       for w in (s.words or [])]} for s in segments]
                    result = {"source_file": audio.name, "language": info.language,
                              "model": args.model, "whisper_device": args.whisper_device, "beam_size": args.beam_size, "vad_filter": not args.no_vad,
                              "initial_prompt": prompt, "duration_seconds": info.duration, "segments": rows,
                              "text": " ".join(s["text"] for s in rows)}
                save_json(asr_path, result)
                del model
            if args.reuse_speakers:
                with measure(timings, "reuse_saved_speakers"):
                    diar = json.loads(args.reuse_speakers.read_text(encoding="utf-8"))
                    if diar.get("source_file") != audio.name or "speaker_turns" not in diar:
                        raise ValueError("Speaker result must refer to this audio and contain speaker turns")
            elif diar_path.exists():
                print("Reusing cached speaker turns.", file=sys.stderr)
                diar = json.loads(diar_path.read_text(encoding="utf-8"))
            else:
                if samples is None:
                    with measure(timings, "audio_decode"):
                        samples = decode_audio(audio)
                with measure(timings, "diarization_total"):
                    diar = diarize_audio(audio, num_speakers=args.num_speakers, samples=samples,
                                         timings=timings, device=args.diarization_device)
                save_json(diar_path, diar)
            for key in ("speaker_turns", "exclusive_turns", "diarization_model", "diarization_device"):
                if key in diar:
                    result[key] = diar[key]
            result["source_file"] = audio.name
        if args.align_words and result.get("language") == "fr" and args.reuse_results is None:
            align_path = cached_path("word_alignment", asr_options + ["french_ctc_v1"])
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
            result = label_words(result)
        result.pop('overlap_candidates', None)
        result.pop('overlap_recovery', None)
        lines = []
        for row in result["speaker_segments"]:
            speaker = row["speaker"]
            label = "Speaker " + str(int(speaker.rsplit("_", 1)[-1])) if speaker else "Speaker unknown"
            flag = " [overlap; attribution uncertain]" if row["overlap"] else (" [uncertain]" if row["uncertain"] else "")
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
