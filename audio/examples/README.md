# French conversation examples

Five two-minute excerpts from **LINAGORA's SUMM-RE** development split, [source dataset](https://huggingface.co/datasets/linagora/SUMM-RE/tree/47cb4ec3437ef5497b6092b8c6d1e0b5b1d86dc0), distributed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). We mixed the individual microphone tracks to mono, normalized amplitude, resampled to 16 kHz and extracted the first 120 seconds. The adapted recordings are distributed under the same license.

| Recording | Speakers | Overlapping speech (%) | Difficulty (project classification) |
|---|---:|---:|---|
| 032a_EARH | 3 | 0.40 | Medium (low overlap) |
| 020c_EBPZ | 4 | 6.64 | Medium |
| 004c_PAPH | 4 | 12.76 | Hard |
| 006b_EADH | 4 | 22.33 | Hard |
| 033c_EBPH | 4 | 27.51 | Hard |

From the repository root, try:

```bash
.venv-audio/bin/python audio/transcribe.py audio/examples/032a_EARH.wav --diarization-device cpu
```

These are development examples, not an independent held-out evaluation set. The full optional benchmark is documented separately.
