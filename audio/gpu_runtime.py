import gc
import os
import json
from pathlib import Path
import sys


_handles = []


def configure():
    root = Path(__file__).resolve().parents[1]
    packages = root / ".gpu-packages"
    folders = []
    if (packages / "ready.json").exists() and os.environ.get("VSM_GPU_PACKAGES", "1") != "0":
        sys.path.insert(0, str(packages))
        folders.append(packages / "torch/lib")
    folders.append(root.parent / ".runtime-ollama/lib/ollama/cuda_v12")
    for folder in reversed(folders):
        if folder.is_dir():
            os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")
            if hasattr(os, "add_dll_directory"):
                _handles.append(os.add_dll_directory(str(folder)))


def whisper_device(requested):
    if requested != "auto":
        return requested
    try:
        import ctranslate2
        return "cuda" if ctranslate2.get_cuda_device_count() else "cpu"
    except (ImportError, RuntimeError):
        return "cpu"


def local_model(name, directory):
    snapshots = directory / ("models--Systran--faster-whisper-" + name) / "snapshots"
    if snapshots.exists():
        for snapshot in snapshots.iterdir():
            if (snapshot / "model.bin").exists():
                return str(snapshot)
    return name


def segment_rows(segments, offset=0, progress=None):
    rows = []
    for segment in segments:
        row = {'start': offset + float(segment.start), 'end': offset + float(segment.end),
               'text': segment.text.strip(), 'words': []}
        for key in ('avg_logprob', 'no_speech_prob'):
            value = getattr(segment, key, None)
            if value is not None:
                row[key] = float(value)
        for word in segment.words or []:
            item = {'start': offset + float(word.start), 'end': offset + float(word.end), 'text': word.word}
            probability = getattr(word, 'probability', None)
            if probability is not None:
                item['probability'] = float(probability)
            row['words'].append(item)
        rows.append(row)
        if progress:
            progress(row['end'])
    return rows


def recognize(samples, args, timings, measure):
    from faster_whisper import WhisperModel
    directory = Path(getattr(args, 'model_dir', None) or Path(__file__).parent / "models").expanduser()
    devices = [args.whisper_device]
    if args.whisper_device == "cuda":
        devices.append("cpu")
    for device in devices:
        model = None
        try:
            with measure(timings, "whisper_model_loading"):
                model = WhisperModel(local_model(args.model, directory), device=device,
                                     compute_type="int8_float16" if device == "cuda" else "int8",
                                     cpu_threads=args.threads, download_root=str(directory))
            with measure(timings, "transcription_inference"):
                segments, info = model.transcribe(samples, task="transcribe",
                    language=None if args.language == "auto" else args.language,
                    beam_size=args.beam_size, word_timestamps=True, vad_filter=not args.no_vad,
                    condition_on_previous_text=not args.no_vad,
                    **({'initial_prompt': args.initial_prompt} if getattr(args, 'initial_prompt', '') else {}))
                duration = getattr(info, 'duration', 0) or 0
                last = [-1]
                def notify(end):
                    percent = min(100, int(100 * end / duration)) if duration else -1
                    if percent > last[0]:
                        last[0] = percent
                        print('@@VSM_PROGRESS ' + json.dumps({'stage': 'transcription', 'fraction': percent / 100}), file=sys.stderr, flush=True)
                rows = segment_rows(segments, progress=notify)
            args.whisper_device = device
            return rows, info
        except RuntimeError as exc:
            if device == "cpu":
                raise
            print(f"GPU transcription unavailable, retrying on CPU: {exc}", file=sys.stderr)
            timings["gpu_fallback"] = True
        finally:
            if model is not None:
                del model
            gc.collect()


def recognize_regions(samples, args, regions, timings, measure):
    from faster_whisper import WhisperModel
    directory = Path(getattr(args, 'model_dir', None) or Path(__file__).parent / 'models').expanduser()
    devices = [args.whisper_device] + (['cpu'] if args.whisper_device == 'cuda' else [])
    for device in devices:
        model = None
        try:
            with measure(timings, 'recovery_model_loading'):
                model = WhisperModel(local_model(args.model, directory), device=device,
                                     compute_type='int8_float16' if device == 'cuda' else 'int8',
                                     cpu_threads=args.threads, download_root=str(directory))
            rows = []
            with measure(timings, 'recovery_inference'):
                for start, end in regions:
                    offset = max(0, start - 1)
                    crop = samples[int(offset * 16000):int((end + 1) * 16000)]
                    segments, _ = model.transcribe(crop, language=None if args.language == 'auto' else args.language,
                                                   beam_size=args.beam_size, word_timestamps=True,
                                                   vad_filter=False, condition_on_previous_text=False,
                                                   **({'initial_prompt': args.initial_prompt} if getattr(args, 'initial_prompt', '') else {}))
                    rows.extend(segment_rows(segments, offset))
            return rows
        except RuntimeError:
            if device == 'cpu':
                raise
            timings['recovery_gpu_fallback'] = True
        finally:
            if model is not None:
                del model
            gc.collect()
