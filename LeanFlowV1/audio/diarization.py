"""Detect who speaks when and overlapping speech, without transcription."""

import argparse
import json
import os
from pathlib import Path
import sys
import time
from collections import Counter, defaultdict


def build_timeline(turns):
    """Partition speaker intervals into spans with their active speaker sets."""
    events = defaultdict(Counter)
    for turn in turns:
        if turn["end"] > turn["start"]:
            events[turn["start"]][turn["speaker"]] += 1
            events[turn["end"]][turn["speaker"]] -= 1
    active = Counter()
    previous = None
    spans = []
    for time in sorted(events):
        speakers = sorted(s for s, count in active.items() if count > 0)
        if previous is not None and time > previous and speakers:
            if spans and spans[-1]["end"] == previous and spans[-1]["speakers"] == speakers:
                spans[-1]["end"] = time
            else:
                spans.append({"start": previous, "end": time, "speakers": speakers})
        active.update(events[time])
        previous = time
    return spans


def diarize_audio(audio, *, num_speakers=None, samples=None, timings=None, device="auto"):
    timings = {} if timings is None else timings
    stage_start = time.perf_counter()
    token = os.environ.get("HF_TOKEN")
    # Disable optional usage telemetry. Audio inference stays on this computer.
    os.environ.setdefault("PYANNOTE_METRICS_ENABLED", "0")
    import torch
    from pyannote.audio import Pipeline
    timings["diarization_imports"] = time.perf_counter() - stage_start

    print("Loading speaker model, then detecting turns and overlap…", file=sys.stderr)
    stage_start = time.perf_counter()
    pipeline = Pipeline.from_pretrained("pyannote/speaker-diarization-community-1", token=token)
    selected_device = ("cuda" if torch.cuda.is_available() else "cpu") if device == "auto" else device
    if selected_device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable. Check the NVIDIA driver and install the CUDA 12.6 PyTorch build.")
    print(f"Speaker detection device: {selected_device}", file=sys.stderr)
    # Small batches limit VRAM usage on the 2 GB MX350.
    pipeline.segmentation_batch_size = 1
    pipeline.embedding_batch_size = 1
    pipeline.to(torch.device(selected_device))
    if selected_device == "cuda":
        torch.cuda.synchronize()
    timings["diarization_model_loading"] = time.perf_counter() - stage_start
    samples = decode_audio(audio) if samples is None else samples
    waveform = torch.from_numpy(samples).unsqueeze(0)
    kwargs = {"num_speakers": num_speakers} if num_speakers is not None else {}
    stage_start = time.perf_counter()
    output = pipeline({"waveform": waveform, "sample_rate": 16000}, **kwargs)
    if selected_device == "cuda":
        torch.cuda.synchronize()
    timings["diarization_inference"] = time.perf_counter() - stage_start
    # Use regular diarization. Exclusive diarization would hide simultaneous speech.
    annotation = output.speaker_diarization
    turns = [{"start": float(turn.start), "end": float(turn.end), "speaker": str(speaker)}
             for turn, _, speaker in annotation.itertracks(yield_label=True)]
    turns.sort(key=lambda turn: (turn["start"], turn["end"], turn["speaker"]))
    timeline = build_timeline(turns)
    result = {
        "schema_version": 1,
        "source_file": audio.name,
        "task": "diarization",
        "diarization_device": selected_device,
        "duration_seconds": waveform.shape[1] / 16000,
        "diarization_model": "pyannote/speaker-diarization-community-1",
        "speaker_turns": turns,
        "exclusive_turns": [
            {"start": float(t.start), "end": float(t.end), "speaker": str(s)}
            for t, _, s in output.exclusive_speaker_diarization.itertracks(yield_label=True)
        ],
        "overlaps": [span for span in timeline if len(span["speakers"]) > 1],
        "timeline": timeline,
    }
    return result



def decode_audio(audio):
    """Decode to mono 16 kHz float32 samples using PyAV; no speech model."""
    import av
    import numpy as np

    chunks = []
    resampler = av.AudioResampler(format="fltp", layout="mono", rate=16000)
    skipped = 0
    with av.open(str(audio)) as container:
        for packet in container.demux(audio=0):
            # Les notes vocales partagées contiennent parfois un paquet abîmé : on le saute au lieu de tout refuser.
            try:
                frames = packet.decode()
            except av.error.InvalidDataError:
                skipped += 1
                continue
            for frame in frames:
                chunks.extend(f.to_ndarray().reshape(-1) for f in resampler.resample(frame))
        chunks.extend(f.to_ndarray().reshape(-1) for f in resampler.resample(None))
    if skipped:
        print(f"Skipped {skipped} damaged audio packet(s).", file=sys.stderr)
    if not chunks:
        raise ValueError("No audio samples decoded.")
    return np.concatenate(chunks).astype(np.float32, copy=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path)
    parser.add_argument("--num-speakers", type=int, help="Known speaker count; otherwise automatic")
    parser.add_argument("--output-dir", type=Path, default=Path("outputs_diarization"))
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--device", choices=["auto", "cpu", "cuda"], default="auto")
    args = parser.parse_args(argv)
    audio = args.audio.expanduser().resolve()
    if not audio.is_file():
        parser.error(f"Audio not found: {audio}")
    if args.num_speakers is not None and args.num_speakers < 1:
        parser.error("--num-speakers must be positive")
    output_dir = args.output_dir.expanduser().resolve()
    json_path = output_dir / (audio.stem + ".json")
    txt_path = output_dir / (audio.stem + ".txt")
    if audio in (json_path, txt_path):
        parser.error("Output must not replace input.")
    if not args.overwrite and any(p.exists() for p in (json_path, txt_path)):
        parser.error("Output exists. Use another --output-dir or --overwrite.")
    try:
        result = diarize_audio(audio, num_speakers=args.num_speakers, device=args.device)
        output_dir.mkdir(parents=True, exist_ok=True)
        mode = "w" if args.overwrite else "x"
        with json_path.open(mode, encoding="utf-8") as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        with txt_path.open(mode, encoding="utf-8") as stream:
            for span in result["timeline"]:
                label = " + ".join(span["speakers"])
                if len(span["speakers"]) > 1:
                    label = "OVERLAP: " + label
                line = f"[{span['start']:.2f}–{span['end']:.2f}] {label}"
                print(line)
                stream.write(line + "\n")
        print(f"JSON: {json_path}\nTimeline: {txt_path}")
        return 0
    except Exception as exc:
        print(f"Diarization failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
