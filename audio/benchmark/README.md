# Optional French audio benchmark

Not required for running the transcription tool. All commands below assume the
repository root as the current directory.

SUMM-RE development benchmark: 20 two-minute excerpts (11 medium, 9 hard).
The baseline performed best overall on this development set.

| Method | DER | cpWER (project metric) |
|---|---:|---:|
| Baseline | 27.88% | 47.63% |
| Short-window refinement | 40.54% | 62.06% |
| Viterbi refinement | 36.93% | 55.82% |

DER includes overlapping speech; cpWER uses speaker permutation and counts
unknown words separately. These are not held-out test results.

Prepare SUMM-RE (https://huggingface.co/datasets/linagora/SUMM-RE,
CC BY-SA 4.0) in a separate virtual environment with `datasets`, `av` and
`numpy`, using manually corrected `dev` or `test` references only.

```bash
python -m venv .venv-dataset
.venv-dataset/bin/pip install datasets av numpy
.venv-dataset/bin/python audio/benchmark/prepare_summre.py /path/to/dataset --meetings 1 --seconds 90
.venv-audio/bin/pip install -r audio/benchmark/requirements.txt
.venv-audio/bin/python audio/benchmark/classify_benchmark.py /path/to/dataset
.venv-audio/bin/python audio/benchmark/run_benchmark.py /path/to/dataset --output-dir /path/to/baseline-results --device cpu
```

Keep datasets, tokens, models, reference transcripts and generated results out
of Git. The main tool does not import or require the benchmark module.

## Automatic speaker-count tuning

`tune_diarization.py` evaluates VBx threshold, Fa, Fb and the minimum clean
speech fraction. It loads the segmentation and speaker-embedding model once
and reuses the features across configurations for each recording. Human
annotations are used only for scoring; the number of speakers is never passed
to the model. Select the profile on development recordings and then use
`--profiles-from` with disjoint recordings for validation.

The optional `--feature-cache` stores local acoustic features for repeated
experiments; keep it private and out of Git. A local `--model-path` lets a
previously downloaded Community-1 model run offline. `--batch-size 1` is safe
for a small GPU; larger CPU batches can accelerate local tests.

`prepare_short_validation.py` crops one- and two-speaker intervals from other
annotated recordings (actual recorded speech, not generated voices).
`evaluate_saved_attribution.py` measures speaker-attributed word error with
fixed ASR words and alternative timelines, without running Whisper again.
