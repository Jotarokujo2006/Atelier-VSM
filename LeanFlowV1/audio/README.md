# Audio processing — EMINES AI-VSM

The release uses faster-whisper for transcription, Pyannote Community-1 for
speaker diarization, and optional French CTC word alignment. It exports
speaker-labelled TXT and JSON. Overlap is detected and flagged; simultaneous
speech is not reliably transcribed separately.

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
device is CPU. To skip French CTC alignment use `--no-align-words`.

## Choosing a Whisper model

Use the `--model` option. You do not need to edit any Python files.

| Model | Suggested use |
| --- | --- |
| `small` (default) | Faster processing, especially on CPUs or weaker GPUs |
| `medium` | A compromise between speed and transcription quality |
| `large-v3` | Higher transcription quality, with greater memory and compute requirements |

Model weights are downloaded automatically on first use. Changing Whisper
does not change the Pyannote diarization model.

For example, with a compatible NVIDIA GPU:

```bash
.venv-audio/bin/python audio/transcribe.py audio/examples/032a_EARH.wav \
  --model large-v3 \
  --whisper-device cuda \
  --diarization-device cuda \
  --output-dir audio/outputs_large
```

For CPU-only processing, use `--whisper-device cpu --diarization-device cpu`
instead. If GPU memory is insufficient, select a smaller model.

## Other useful options

| Option | Purpose |
| --- | --- |
| `--num-speakers 3` | Specify the speaker count if known; omit for automatic detection |
| `--language fr` | French (default); use `auto` for automatic detection |
| `--beam-size 5` | Try wider decoding search, at additional compute cost (default: 1) |
| `--output-dir audio/outputs_test` | Choose where TXT and JSON results are saved |
| `--no-align-words` | Disable optional French CTC alignment |
| `--help` | Display all available options |

Five French recordings are available in [examples/](examples/README.md).
Start with `032a_EARH.wav` for a recording with little overlapping speech.

## Structure

- `transcribe.py`: main entry point, speaker-labelled TXT and JSON.
- `diarization.py`: audio decoding, diarization and overlap detection.
- `word_alignment.py`: optional French word timestamp alignment.
- `benchmark/`: optional evaluation tools, independent of normal transcription.
  See [benchmark/README.md](benchmark/README.md) if included in the repository.

Do not commit recordings, model weights, environments, tokens, or private data.
