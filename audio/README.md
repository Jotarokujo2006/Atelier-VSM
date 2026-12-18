# Audio processing — EMINES AI-VSM

The release uses faster-whisper for transcription, Pyannote Community-1 for
speaker diarization, and optional French CTC word alignment. It exports
speaker-labelled TXT and JSON. Overlap is detected and flagged; simultaneous
speech is not reliably transcribed separately.

## Quality upgrade

The default is Whisper **large-v3**, beam size 5, with automatic GPU selection
and CPU INT8 fallback. For a quicker
run use `--model medium` or `--model small --beam-size 1`. The previous
synthetic experiment with large-v3 found lexical WER of 19.64% with beam 5
versus 21.43% with beam 1 (six synthetic recordings); this does not establish
performance on real meetings. The VSM vocabulary prompt did not improve
the synthetic benchmark and is not enabled.

JSON preserves the existing schema and adds word probabilities,
`min_word_probability`, `review_required`, `contains_quantity` and
`review_summary`. These are review hints; probabilities are not verified
accuracy, and the quantity flag is a simple heuristic, not data extraction.
The text is never automatically rewritten to guess industrial quantities.

On six additional real French meetings not used to tune the final configuration,
WER improved from 34.77% to 31.71%, DER from 29.15% to 24.39%, and cpWER
from 51.00% to 40.57%. See `benchmark/RESULTS.md` for limitations.

## Integration contract

Run `python audio/transcribe.py recording.wav --output-dir results` from the
repository root. The consumer should read `results/recording.json` and use its
`speaker_segments` list in chronological order. Each segment has `start`, `end`
(seconds), `speaker` (anonymous label or null), `text`, `overlap`, `uncertain`,
and `review_required`. Use the latter flags to request human review, especially
when extracting quantities. Top-level `text` is the unlabelled transcription.
New exports include `source_sha256` to detect accidental reuse of a different
audio file with the same filename. Older JSON without this field remains readable.

Run lightweight checks without downloading models:

```bash
python -m unittest discover -s audio/tests -v
```

## Speaker assignment and experiments

The number of speakers is estimated automatically unless `--num-speakers N`
is supplied. `--diarization-profile THRESHOLD FA FB` and
`--min-active-ratio RATIO` override the VBx clustering configuration. They are
intended for reproducible evaluation, not manual guessing of the speaker count.
The default guarded `--adaptive-diarization` selects a configuration based on the initial
speaker count and predicted speech overlap. It reuses acoustic features rather
than running the neural model twice. A guard rejects unusually large changes
in the detected count. `--no-adaptive-diarization` selects the
original configuration. See `benchmark/RESULTS.md` for measured performance.
Tiny timestamp gaps (up to 0.1 s) can be attributed to a uniquely nearby speaker;
such words still receive an uncertainty flag. Set `--speaker-gap 0` to disable.

When a recording has already been transcribed, you can combine its saved word
timestamps with a new diarization result without rerunning Whisper:

```bash
python audio/transcribe.py recording.wav --reuse-results old/audio.json \
  --relabel-with new_diarization/audio.json --no-align-words --output-dir relabeled
```

Use the same original recording for both input results. Speaker IDs are local to
each recording, not persistent identities or actual names.

## Installation

Use a dedicated Python 3.12 virtual environment, install the dependencies in
`audio/requirements.txt`, and accept the model conditions at
https://huggingface.co/pyannote/speaker-diarization-community-1 . Set `HF_TOKEN`
in your local environment; never commit it. For GPU use, install compatible
PyTorch/TorchAudio and CUDA libraries for your machine. CPU is supported.

```bash
python -m venv .venv-audio
.venv-audio/bin/pip install -r audio/requirements.txt
.venv-audio/bin/python audio/transcribe.py recording.mp3 --diarization-device cpu
```

On compatible GPUs use `--diarization-device cuda`; optionally use
`--whisper-device cuda` when CUDA 12/cuDNN 9 are available. The default Whisper
device is selected automatically. Use `--whisper-device cpu` to force CPU.
To skip French CTC alignment use `--no-align-words`.

For a laptop with only 2 GB of dedicated GPU memory, run Whisper on CPU and
leave GPU acceleration to diarization. `--model-dir /path/to/ssd/whisper`
places Whisper model downloads on the external drive. First-run model
downloads require internet; later cached runs can work offline.
Use `--diarization-model-path /path/to/community-1/snapshot` to select a local
Community-1 model without needing to access the model hub.

## Structure

- `transcribe.py`: main entry point, speaker-labelled TXT and JSON.
- `diarization.py`: audio decoding, diarization and overlap detection.
- `word_alignment.py`: optional French word timestamp alignment.
- `gpu_runtime.py`: local model lookup, word confidence and GPU/CPU fallback.
- `speech_recovery.py`: detection and targeted recovery of speech missing from ASR.
- `benchmark/`: optional evaluation tools, independent of normal transcription.
  See [benchmark/README.md](benchmark/README.md) if included in the repository.

Do not commit recordings, model weights, environments, tokens, or private data.

## Local integration

Integrated from `feature/audio` commit `4c0a51bf49c1d9ac2b3db12f3ff4580c183ca268`.
The adaptive diarization, confidence fields, relabeling and source hashes coexist
with the existing laptop GPU support. Diarization runs in FP32 and retries on CPU
if GPU memory is insufficient. Cache keys separate the new confidence and adaptive
outputs from previous results.

New transcription runs compare detected speech with ASR segment coverage and
retry uncovered intervals of at least 2.5 seconds without VAD. Recovered words
are restricted to the uncovered intervals; unresolved intervals produce warnings.
This check cannot detect every missing word inside an otherwise covered segment,
and diarization false positives may also trigger it. Use `--no-repair-gaps` to
disable recovery. `--reuse-results` preserves the no-ASR relabeling contract.
Recovery is not a measured accuracy guarantee.
