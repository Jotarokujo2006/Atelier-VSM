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

## Structure

- `transcribe.py`: main entry point, speaker-labelled TXT and JSON.
- `diarization.py`: audio decoding, diarization and overlap detection.
- `word_alignment.py`: optional French word timestamp alignment.
- `benchmark/`: optional evaluation tools, independent of normal transcription.
  See [benchmark/README.md](benchmark/README.md) if included in the repository.

Do not commit recordings, model weights, environments, tokens, or private data.
