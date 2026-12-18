"""Detect who speaks when and overlapping speech, without transcription."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from collections import Counter, defaultdict
from functools import partial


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


# Candidate routing rule evaluated separately from the fixed-profile grid.
# It uses only model predictions, never a supplied participant count.
BASELINE_PROFILE = (0.60, 0.07, 0.80, 0.20)
GENERAL_PROFILE = (0.65, 0.12, 0.80, 0.20)
SHORT_TURN_PROFILE = (0.60, 0.12, 0.40, 0.10)


def adaptive_profile(turns):
    spans = build_timeline(turns)
    spoken = sum(s['end']-s['start'] for s in spans)
    overlap = sum(s['end']-s['start'] for s in spans if len(s['speakers']) > 1)
    count = len({t['speaker'] for t in turns})
    if count <= 1:
        return BASELINE_PROFILE
    if count == 2 and spoken and overlap/spoken <= .05:
        return SHORT_TURN_PROFILE
    return GENERAL_PROFILE


def accept_adaptive_candidate(baseline_turns, candidate_turns, profile):
    """Reject unusually large clustering splits (a sign of unstable identities)."""
    baseline_count = len({t['speaker'] for t in baseline_turns})
    candidate_count = len({t['speaker'] for t in candidate_turns})
    # Allow two new voices on the low-overlap branch, but only one on the
    # noisier branch. This is a relative safeguard, not a fixed participant cap.
    allowance = 2 if profile == SHORT_TURN_PROFILE else 1
    return max(0, baseline_count - 1) <= candidate_count <= baseline_count + allowance


def validate_profile(profile, min_active_ratio=None):
    if profile is not None:
        threshold, fa, fb = profile
        if not (0.5 <= threshold <= 0.8 and 0.01 <= fa <= 0.5 and 0.01 <= fb <= 15):
            raise ValueError("Invalid VBx profile: threshold [0.5, 0.8], Fa [0.01, 0.5], Fb [0.01, 15]")
    if min_active_ratio is not None and not 0.03 <= min_active_ratio <= 0.20:
        raise ValueError("Minimum active ratio must be within [0.03, 0.20]")


def diarize_audio(audio, *, num_speakers=None, samples=None, timings=None, device="auto", profile=None, min_active_ratio=None, adaptive=True, model_path=None):
    validate_profile(profile, min_active_ratio)
    timings = {} if timings is None else timings
    stage_start = time.perf_counter()
    token = os.environ.get("HF_TOKEN")
    # Disable optional usage telemetry. Audio inference stays on this computer.
    os.environ.setdefault("PYANNOTE_METRICS_ENABLED", "0")
    import torch
    torch.set_num_threads(min(8, max(1, (os.cpu_count() or 2) // 2)))
    from pyannote.audio import Pipeline
    timings["diarization_imports"] = time.perf_counter() - stage_start

    print("Loading speaker model, then detecting turns and overlap…", file=sys.stderr)
    stage_start = time.perf_counter()
    from pyannote.audio.utils import hf_hub
    from huggingface_hub.errors import LocalEntryNotFoundError
    download = hf_hub.hf_hub_download
    def local_first(*args, **kwargs):
        try:
            return download(*args, **dict(kwargs, local_files_only=True))
        except LocalEntryNotFoundError:
            return download(*args, **kwargs)
    hf_hub.hf_hub_download = local_first
    try:
        pipeline = Pipeline.from_pretrained(str(model_path) if model_path else "pyannote/speaker-diarization-community-1", token=token)
    finally:
        hf_hub.hf_hub_download = download
    if profile is not None:
        pipeline.clustering.threshold, pipeline.clustering.Fa, pipeline.clustering.Fb = profile
    if min_active_ratio is not None:
        pipeline.clustering.filter_embeddings = partial(pipeline.clustering.filter_embeddings, min_active_ratio=min_active_ratio)
    selected_device = ("cuda" if torch.cuda.is_available() else "cpu") if device == "auto" else device
    if selected_device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable. Check the NVIDIA driver and install the CUDA 12.6 PyTorch build.")
    print(f"Speaker detection device: {selected_device}", file=sys.stderr)
    batch = int(os.environ.get("VSM_SPEAKER_BATCH", "2" if selected_device == "cuda" else "8"))
    pipeline.segmentation_batch_size = batch
    pipeline.embedding_batch_size = batch
    pipeline.to(torch.device(selected_device))
    if selected_device == "cuda":
        torch.cuda.synchronize()
    timings["diarization_model_loading"] = time.perf_counter() - stage_start
    samples = decode_audio(audio) if samples is None else samples
    waveform = torch.from_numpy(samples).unsqueeze(0)
    kwargs = {"num_speakers": num_speakers} if num_speakers is not None else {}
    stage_start = time.perf_counter()
    routed = adaptive and num_speakers is None and profile is None and min_active_ratio is None
    routing = None
    original_filter_before = pipeline.clustering.filter_embeddings
    def run_inference():
        nonlocal routing, min_active_ratio
        pipeline.clustering.filter_embeddings = original_filter_before
        try:
            with torch.inference_mode():
                if routed:
                    from pyannote.audio.utils.reproducibility import fix_reproducibility
                    fix_reproducibility(torch.device(selected_device))
                    pipeline.training = True  # reuse inference features; no weight updates
                    file = pipeline.prepare_one({"waveform": waveform, "sample_rate": 16000, "uri": audio.name})
                    original_filter = pipeline.clustering.filter_embeddings
                    pipeline.clustering.threshold, pipeline.clustering.Fa, pipeline.clustering.Fb = BASELINE_PROFILE[:3]
                    output = pipeline.apply(file)
                    baseline_turns = [{"start": float(t.start), "end": float(t.end), "speaker": str(s)}
                                      for t, _, s in output.speaker_diarization.itertracks(yield_label=True)]
                    chosen = adaptive_profile(baseline_turns)
                    routing = {"baseline_speaker_count": len({t["speaker"] for t in baseline_turns}),
                               "selected_profile": list(chosen)}
                    if chosen != BASELINE_PROFILE:
                        baseline_output = output
                        pipeline.clustering.threshold, pipeline.clustering.Fa, pipeline.clustering.Fb = chosen[:3]
                        min_active_ratio = chosen[3]
                        pipeline.clustering.filter_embeddings = partial(original_filter, min_active_ratio=min_active_ratio)
                        candidate = pipeline.apply(file)
                        candidate_turns = [{"start": float(t.start), "end": float(t.end), "speaker": str(s)}
                                           for t, _, s in candidate.speaker_diarization.itertracks(yield_label=True)]
                        routing["candidate_speaker_count"] = len({t["speaker"] for t in candidate_turns})
                        if accept_adaptive_candidate(baseline_turns, candidate_turns, chosen):
                            output = candidate
                        else:
                            output = baseline_output
                            pipeline.clustering.threshold, pipeline.clustering.Fa, pipeline.clustering.Fb = BASELINE_PROFILE[:3]
                            min_active_ratio = BASELINE_PROFILE[3]
                            routing["rejected_profile"] = list(chosen)
                            routing["selected_profile"] = list(BASELINE_PROFILE)
                    pipeline.training = False
                else:
                    output = pipeline({"waveform": waveform, "sample_rate": 16000}, **kwargs)
                return output
        finally:
            pipeline.training = False
    try:
        output = run_inference()
    except torch.cuda.OutOfMemoryError:
        print("GPU speaker detection out of memory, retrying on CPU.", file=sys.stderr)
        selected_device = "cpu"
        pipeline.to(torch.device("cpu"))
        torch.cuda.empty_cache()
        output = run_inference()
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
        "diarization_profile": {"threshold": float(pipeline.clustering.threshold), "fa": float(pipeline.clustering.Fa), "fb": float(pipeline.clustering.Fb), "min_active_ratio": min_active_ratio if min_active_ratio is not None else 0.20},
        "diarization_mode": "adaptive_v2" if routed else "fixed",
        "diarization_routing": routing,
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
    with av.open(str(audio)) as container:
        damaged = 0
        for packet in container.demux(audio=0):
            try:
                frames = packet.decode()
            except av.error.InvalidDataError:
                damaged += 1
                if damaged > 3 or not chunks:
                    raise
                print("Paquet audio illisible ignoré, vérifier l'enregistrement.", flush=True)
                continue
            for frame in frames:
                chunks.extend(f.to_ndarray().reshape(-1) for f in resampler.resample(frame))
        chunks.extend(f.to_ndarray().reshape(-1) for f in resampler.resample(None))
    if not chunks:
        raise ValueError("No audio samples decoded.")
    return np.concatenate(chunks).astype(np.float32, copy=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path)
    parser.add_argument("--num-speakers", type=int, help="Known speaker count; otherwise automatic")
    parser.add_argument("--diarization-profile", nargs=3, type=float, metavar=("THRESHOLD", "FA", "FB"), help="Optional VBx clustering parameters")
    parser.add_argument("--min-active-ratio", type=float, help="Optional minimum clean speech ratio for clustering")
    parser.add_argument("--adaptive-diarization", action=argparse.BooleanOptionalAction, default=True, help="Choose clustering profile from predicted turn-taking conditions (default)")
    parser.add_argument("--diarization-model-path", type=Path, help="Optional local Community-1 model directory")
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
        result = diarize_audio(audio, num_speakers=args.num_speakers, device=args.device, profile=args.diarization_profile, min_active_ratio=args.min_active_ratio, adaptive=args.adaptive_diarization, model_path=args.diarization_model_path)
        with audio.open('rb') as stream:
            result['source_sha256'] = hashlib.file_digest(stream, 'sha256').hexdigest()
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
